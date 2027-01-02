"""Règles de la Trésorerie. Toute écriture passe par ``_write`` : transaction sérialisée."""

from __future__ import annotations

import base64
import binascii
import hashlib
import logging
import re
import uuid
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import case, func, select, update
from sqlalchemy.orm import Session, sessionmaker

from vorpal.core.audit import AuditLog
from vorpal.core.events import Event, EventBus
from vorpal.core.security import AuthorizationService, User
from vorpal.modules.tresorerie.errors import (
    TreasuryConflictError,
    TreasuryNotFoundError,
    TreasuryValidationError,
)
from vorpal.modules.tresorerie.manifest import EVENT_MOVEMENT_VALIDATED
from vorpal.modules.tresorerie.models import (
    AccountModel,
    AttachmentModel,
    ClosingModel,
    MovementModel,
    SettingsModel,
)
from vorpal.modules.tresorerie.statements import StatementBook

_log = logging.getLogger("vorpal.tresorerie")

KINDS = ("cash", "bank", "mpesa", "airtel", "orange")
CURRENCIES = ("USD", "CDF")
OUT_CATEGORIES = (
    "fournisseur", "salaire", "loyer", "transport", "carburant", "electricite_eau",
    "communication", "impots_taxes", "frais_bancaires", "autre_depense",
)
IN_CATEGORIES = ("apport", "solde_initial", "autre_recette")
#: Méthode d'encaissement de Ventes -> types de compte possibles.
METHOD_KINDS: Mapping[str, tuple[str, ...]] = {
    "CASH": ("cash",),
    "BANK_TRANSFER": ("bank",),
    "MOBILE_MONEY": ("mpesa", "airtel", "orange"),
}
THRESHOLDS = ("approval_usd", "approval_cdf", "receipt_usd", "receipt_cdf")
MAX_ATTACHMENT = 2 * 1024 * 1024
MAX_MINOR = 10**15
_MAGIC = ((b"%PDF-", "application/pdf"), (b"\x89PNG\r\n\x1a\n", "image/png"), (b"\xff\xd8\xff", "image/jpeg"))
_UNSAFE = re.compile(r"[^A-Za-z0-9._ -]")


def money(minor: int) -> str:
    return f"{Decimal(minor).scaleb(-2):.2f}"


def parse_amount(raw: str, *, zero: bool = False) -> int:
    try:
        value = Decimal(raw)
    except InvalidOperation as exc:
        raise TreasuryValidationError("Montant illisible.", "treasury_amount") from exc
    if not value.is_finite():
        raise TreasuryValidationError("Montant illisible.", "treasury_amount")
    minor = value.scaleb(2)
    if minor != minor.to_integral_value() or not (0 if zero else 1) <= minor <= MAX_MINOR:
        raise TreasuryValidationError(
            "Le montant doit être positif, avec au plus deux décimales.", "treasury_amount"
        )
    return int(minor)


def _text(raw: str, label: str) -> str:
    value = raw.strip()
    if not value:
        raise TreasuryValidationError(f"{label} : champ obligatoire.")
    return value


@dataclass(frozen=True)
class Receipt:
    """Encaissement de Ventes, tel que la Plateforme le transmet."""

    payment_id: str
    customer_id: str
    customer_name: str
    amount: Decimal
    currency: str
    method: str
    payment_date: date
    reference: str | None
    cancelled: bool


class TreasuryService:
    def __init__(
        self,
        sessions: sessionmaker[Session],
        authz: AuthorizationService,
        audit: AuditLog,
        bus: EventBus,
        clock: Callable[[], datetime],
    ) -> None:
        self._sessions, self._authz, self._audit, self._bus, self._clock = (
            sessions, authz, audit, bus, clock,
        )
        self.statements = StatementBook(self)

    # ------------------------------------------------------------------ outils
    def can(self, actor: User, permission: str) -> bool:
        return self._authz.check(actor, permission)

    @contextmanager
    def _write(self) -> Iterator[Session]:
        """Une écriture à la fois par entreprise : la mise à jour du compteur verrouille la ligne."""
        with self._sessions() as session, session.begin():
            session.execute(update(SettingsModel).values(version=SettingsModel.version + 1))
            yield session

    def _log_action(self, actor: str, action: str, entity_id: str, after: dict[str, Any]) -> None:
        self._audit.record(
            user=actor, action=action, entity="treasury", entity_id=entity_id, before=None, after=after
        )

    def _publish(self, rows: Sequence[MovementModel]) -> None:
        """Après commit, pour la comptabilité (si elle est active)."""
        for row in rows:
            if row.status != "VALIDATED" or row.source_type == "sales_payment":
                continue
            self._bus.publish(
                Event(
                    type=EVENT_MOVEMENT_VALIDATED,
                    payload={
                        "movement_id": row.id, "group_id": row.group_id, "direction": row.direction,
                        "amount": money(row.amount_minor), "currency": row.currency,
                        "movement_date": row.movement_date.isoformat(), "category": row.category,
                        "account_kind": self._kind(row.account_id), "reverses_id": row.reverses_id,
                        "counterparty_id": row.counterparty_id,
                        "settled_currency": row.settled_currency,
                    },
                    occurred_at=self._clock(),
                    correlation_id=row.id,
                    source_module="tresorerie",
                )
            )

    def _kind(self, account_id: str) -> str:
        with self._sessions() as session:
            return str(session.get_one(AccountModel, account_id).kind)

    @staticmethod
    def _account(session: Session, account_id: str) -> AccountModel:
        account = session.get(AccountModel, account_id)
        if account is None:
            raise TreasuryNotFoundError("Compte introuvable.")
        if not account.is_active:
            raise TreasuryConflictError("Ce compte est désactivé.", "treasury_account_inactive")
        return account

    @staticmethod
    def _balance(session: Session, account_id: str, status: str = "VALIDATED") -> int:
        signed = case(
            (MovementModel.direction == "IN", MovementModel.amount_minor),
            else_=-MovementModel.amount_minor,
        )
        total = session.scalar(
            select(func.sum(signed)).where(
                MovementModel.account_id == account_id, MovementModel.status == status
            )
        )
        return int(total or 0)

    @staticmethod
    def _over(session: Session, name: str, currency: str, minor: int) -> bool:
        limit = getattr(session.get_one(SettingsModel, 1), f"{name}_{currency.lower()}")
        return limit is not None and minor > limit

    def _attachment(
        self, session: Session, currency: str, minor: int, raw: Mapping[str, str] | None
    ) -> str | None:
        if raw is None:
            if self._over(session, "receipt", currency, minor):
                raise TreasuryValidationError(
                    "Un justificatif est obligatoire pour ce montant.", "treasury_receipt_required"
                )
            return None
        try:
            data = base64.b64decode(raw["content_base64"], validate=True)
        except (binascii.Error, ValueError) as exc:
            raise TreasuryValidationError("Justificatif illisible.", "treasury_receipt_type") from exc
        content_type = next((kind for magic, kind in _MAGIC if data.startswith(magic)), None)
        if content_type is None:
            raise TreasuryValidationError(
                "Justificatif : PDF, PNG ou JPEG uniquement.", "treasury_receipt_type"
            )
        if len(data) > MAX_ATTACHMENT:
            raise TreasuryValidationError("Justificatif : 2 Mo au plus.", "treasury_receipt_size")
        ident = str(uuid.uuid4())
        session.add(
            AttachmentModel(
                id=ident, filename=_UNSAFE.sub("_", raw["filename"])[:160] or "justificatif",
                content_type=content_type, sha256=hashlib.sha256(data).hexdigest(), data=data,
            )
        )
        session.flush()
        return ident

    def _row(self, actor: User | None, **values: Any) -> MovementModel:
        values.setdefault("id", str(uuid.uuid4()))
        values.setdefault("group_id", values["id"])
        values.setdefault("status", "VALIDATED")
        return MovementModel(
            created_by=actor.username if actor else "automatique (Ventes)",
            created_by_id=actor.id if actor else "",
            created_at=self._clock(),
            **values,
        )

    def _dicts(self, session: Session, rows: Sequence[MovementModel]) -> list[dict[str, Any]]:
        names = dict(session.execute(select(AccountModel.id, AccountModel.name)).all())
        reversed_ids = set(
            session.scalars(
                select(MovementModel.reverses_id).where(
                    MovementModel.reverses_id.in_([r.id for r in rows]),
                    MovementModel.status != "REJECTED",
                )
            )
        )
        return [
            {
                "id": r.id, "group_id": r.group_id, "account_id": r.account_id,
                "account_name": names[r.account_id], "direction": r.direction,
                "amount": money(r.amount_minor), "currency": r.currency,
                "movement_date": r.movement_date.isoformat(), "reason": r.reason,
                "category": r.category, "counterparty": r.counterparty,
                "created_by": r.created_by, "status": r.status, "approved_by": r.decided_by,
                "decision_note": r.decision_note, "source_type": r.source_type,
                "source_id": r.source_id, "reverses_id": r.reverses_id,
                "reversed": r.id in reversed_ids, "has_attachment": r.attachment_id is not None,
                "settled_amount": None if r.settled_minor is None else money(r.settled_minor),
                "settled_currency": r.settled_currency,
            }
            for r in rows
        ]

    # ------------------------------------------------------------------ comptes et seuils
    def accounts(self, actor: User) -> list[dict[str, Any]]:
        """Sans ``tresorerie.report``, aucun solde : le comptage du soir reste aveugle."""
        show = self.can(actor, "tresorerie.report")
        with self._sessions() as session:
            return [
                {
                    "id": a.id, "name": a.name, "kind": a.kind, "currency": a.currency,
                    "active": a.is_active,
                    "balance": money(self._balance(session, a.id)) if show else None,
                    "pending": money(self._balance(session, a.id, "PENDING")) if show else None,
                }
                for a in session.scalars(select(AccountModel).order_by(AccountModel.name))
            ]

    def create_account(
        self, actor: User, account_id: str, name: str, kind: str, currency: str
    ) -> dict[str, Any]:
        if kind not in KINDS or currency not in CURRENCIES:
            raise TreasuryValidationError("Type de compte ou devise inconnu.")
        name = _text(name, "Nom")
        with self._write() as session:
            if session.get(AccountModel, account_id) is None:
                if session.scalar(select(AccountModel.id).where(AccountModel.name == name)):
                    raise TreasuryConflictError("Ce nom de compte existe déjà.", "treasury_duplicate_name")
                session.add(
                    AccountModel(
                        id=account_id, name=name, kind=kind, currency=currency,
                        created_by=actor.username, created_at=self._clock(),
                    )
                )
        self._log_action(actor.username, "TREASURY_ACCOUNT", account_id, {"name": name, "currency": currency})
        return next(a for a in self.accounts(actor) if a["id"] == account_id)

    def set_account_active(self, actor: User, account_id: str, active: bool) -> dict[str, Any]:
        with self._write() as session:
            account = session.get(AccountModel, account_id)
            if account is None:
                raise TreasuryNotFoundError("Compte introuvable.")
            if not active and (
                self._balance(session, account_id) or self._balance(session, account_id, "PENDING")
            ):
                raise TreasuryConflictError(
                    "Videz le compte avant de le désactiver.", "treasury_account_not_empty"
                )
            account.is_active = active
        self._log_action(actor.username, "TREASURY_ACCOUNT", account_id, {"active": active})
        return next(a for a in self.accounts(actor) if a["id"] == account_id)

    def settings(self) -> dict[str, str | None]:
        with self._sessions() as session:
            row = session.get_one(SettingsModel, 1)
            return {
                name: None if getattr(row, name) is None else money(getattr(row, name))
                for name in THRESHOLDS
            }

    def set_settings(self, actor: User, values: Mapping[str, str | None]) -> dict[str, str | None]:
        parsed = {
            name: None if (raw := values.get(name)) is None else parse_amount(raw, zero=True)
            for name in THRESHOLDS
        }
        with self._write() as session:
            row = session.get_one(SettingsModel, 1)
            for name, value in parsed.items():
                setattr(row, name, value)
        result = self.settings()
        self._log_action(actor.username, "TREASURY_THRESHOLDS", "settings", dict(result))
        return result

    # ------------------------------------------------------------------ mouvements
    def record(
        self,
        actor: User,
        *,
        movement_id: str,
        kind: str,
        account_id: str,
        amount: str,
        movement_date: date,
        reason: str,
        category: str,
        counterparty: str,
        to_account_id: str | None = None,
        to_amount: str | None = None,
        attachment: Mapping[str, str] | None = None,
    ) -> list[dict[str, Any]]:
        minor = parse_amount(amount)
        reason = _text(reason, "Motif")
        if movement_date > self._clock().date() + timedelta(days=1):
            raise TreasuryValidationError("La date ne peut pas être dans le futur.", "treasury_future_date")
        allowed = {"in": IN_CATEGORIES, "out": OUT_CATEGORIES, "transfer": ("transfert",)}[kind]
        if category not in allowed:
            raise TreasuryValidationError("Catégorie inconnue pour ce mouvement.", "treasury_category")
        if category == "fournisseur":
            counterparty = _text(counterparty, "Bénéficiaire")
        with self._write() as session:
            if session.get(MovementModel, movement_id) is not None:
                return self._group(session, movement_id)
            source = self._account(session, account_id)
            pending = kind != "in" and self._over(session, "approval", source.currency, minor)
            status = "PENDING" if pending else "VALIDATED"
            common: dict[str, Any] = {
                "group_id": movement_id, "movement_date": movement_date, "reason": reason,
                "category": category, "status": status, "source_type": "manual",
                "attachment_id": self._attachment(session, source.currency, minor, attachment),
            }
            if kind == "transfer":
                if to_account_id is None or to_account_id == account_id:
                    raise TreasuryValidationError("Choisissez un autre compte de destination.", "treasury_transfer")
                target = self._account(session, to_account_id)
                if target.currency != source.currency and to_amount is None:
                    raise TreasuryValidationError(
                        "Change : saisissez le montant remis et le montant reçu.", "treasury_both_amounts"
                    )
                received = minor if to_amount is None else parse_amount(to_amount)
                if target.currency == source.currency and received != minor:
                    raise TreasuryValidationError("Même devise : les montants sont égaux.", "treasury_transfer")
                rows = [
                    self._row(actor, id=movement_id, account_id=source.id, direction="OUT", amount_minor=minor,
                              currency=source.currency, counterparty=target.name, **common),
                    self._row(actor, account_id=target.id, direction="IN", amount_minor=received,
                              currency=target.currency, counterparty=source.name, **common),
                ]
            else:
                rows = [
                    self._row(actor, id=movement_id, account_id=source.id,
                              direction="IN" if kind == "in" else "OUT", amount_minor=minor,
                              currency=source.currency, counterparty=_text(counterparty, "Bénéficiaire ou payeur"),
                              **common)
                ]
            session.add_all(rows)
            session.flush()
            result = self._dicts(session, rows)
        self._log_action(actor.username, "TREASURY_MOVEMENT", movement_id,
                         {"type": kind, "amount": money(minor), "status": status})
        self._publish(rows)
        return result

    def pay_supplier(
        self,
        actor: User,
        *,
        movement_id: str,
        account_id: str,
        invoice_id: str,
        invoice_total: Decimal,
        invoice_currency: str,
        invoice_reference: str,
        supplier_id: str,
        supplier_name: str,
        amount: str,
        settled_amount: str | None,
        movement_date: date,
        reason: str,
        attachment: Mapping[str, str] | None = None,
    ) -> list[dict[str, Any]]:
        """Paiement total ou partiel. ``settled_amount`` : ce qui est réglé dans la devise de la facture."""
        minor = parse_amount(amount)
        reason = _text(reason, "Motif")
        if movement_date > self._clock().date() + timedelta(days=1):
            raise TreasuryValidationError("La date ne peut pas être dans le futur.", "treasury_future_date")
        with self._write() as session:
            if session.get(MovementModel, movement_id) is not None:
                return self._group(session, movement_id)
            source = self._account(session, account_id)
            if source.currency != invoice_currency and settled_amount is None:
                raise TreasuryValidationError(
                    "Devises différentes : saisissez le montant remis et le montant réglé.",
                    "treasury_both_amounts",
                )
            settled = minor if settled_amount is None else parse_amount(settled_amount)
            if source.currency == invoice_currency and settled != minor:
                raise TreasuryValidationError("Même devise : les montants sont égaux.", "treasury_both_amounts")
            paid, pending = self._invoice_paid(session, invoice_id)
            if settled > parse_amount(str(invoice_total), zero=True) - paid - pending:
                raise TreasuryConflictError(
                    "Le paiement dépasse le reste à payer de la facture.", "treasury_overpayment"
                )
            waiting = self._over(session, "approval", source.currency, minor)
            row = self._row(
                actor, id=movement_id, account_id=source.id, direction="OUT", amount_minor=minor,
                currency=source.currency, movement_date=movement_date,
                reason=f"{reason} (facture {invoice_reference})"[:500], category="fournisseur",
                counterparty=supplier_name, counterparty_id=supplier_id,
                status="PENDING" if waiting else "VALIDATED", source_type="supplier_invoice",
                source_id=invoice_id, settled_minor=settled, settled_currency=invoice_currency,
                attachment_id=self._attachment(session, source.currency, minor, attachment),
            )
            session.add(row)
            session.flush()
            result = self._dicts(session, [row])
        self._log_action(actor.username, "TREASURY_SUPPLIER_PAYMENT", movement_id,
                         {"invoice": invoice_id, "amount": money(minor), "settled": money(settled)})
        self._publish([row])
        return result

    @staticmethod
    def _invoice_paid(session: Session, invoice_id: str) -> tuple[int, int]:
        """(réglé net, en attente d'approbation) en devise de la facture."""
        rows = session.scalars(
            select(MovementModel).where(
                MovementModel.source_type == "supplier_invoice", MovementModel.source_id == invoice_id
            )
        )
        paid = pending = 0
        for row in rows:
            value = row.settled_minor or 0
            if row.status == "VALIDATED":
                paid += value if row.direction == "OUT" else -value
            elif row.status == "PENDING" and row.direction == "OUT":
                pending += value
        return paid, pending

    def invoices_paid(self, invoice_ids: Sequence[str]) -> dict[str, tuple[Decimal, Decimal]]:
        with self._sessions() as session:
            return {
                ident: (Decimal(money(paid)), Decimal(money(pending)))
                for ident in invoice_ids
                for paid, pending in [self._invoice_paid(session, ident)]
            }

    def _group(self, session: Session, movement_id: str) -> list[dict[str, Any]]:
        row = session.get(MovementModel, movement_id)
        if row is None:
            raise TreasuryNotFoundError("Mouvement introuvable.")
        rows = session.scalars(
            select(MovementModel).where(MovementModel.group_id == row.group_id)
            .order_by(MovementModel.direction.desc())
        ).all()
        return self._dicts(session, rows)

    def _pending(self, session: Session, movement_id: str) -> list[MovementModel]:
        row = session.get(MovementModel, movement_id)
        if row is None:
            raise TreasuryNotFoundError("Mouvement introuvable.")
        if row.status != "PENDING":
            raise TreasuryConflictError("Ce mouvement n'attend pas d'approbation.", "treasury_not_pending")
        return list(session.scalars(select(MovementModel).where(MovementModel.group_id == row.group_id)))

    def decide(
        self, actor: User, movement_id: str, *, approve: bool, note: str = ""
    ) -> list[dict[str, Any]]:
        with self._write() as session:
            rows = self._pending(session, movement_id)
            author = rows[0].created_by_id == actor.id
            if approve and author:
                raise TreasuryConflictError(
                    "Une seconde personne doit approuver : vous avez saisi ce mouvement.",
                    "treasury_second_person",
                )
            for row in rows:
                row.status = "VALIDATED" if approve else "REJECTED"
                row.decided_by, row.decided_at = actor.username, self._clock()
                row.decision_note = note.strip() or None
            session.flush()
            result = self._dicts(session, rows)
        action = "TREASURY_APPROVED" if approve else "TREASURY_REJECTED"
        self._log_action(actor.username, action, movement_id, {"note": note})
        self._publish(rows)
        return result

    def reverse(self, actor: User, movement_id: str, new_id: str, reason: str) -> list[dict[str, Any]]:
        """Correction par mouvement inverse ; une sortie au-dessus du seuil attend une seconde personne."""
        reason = _text(reason, "Motif")
        with self._write() as session:
            if session.get(MovementModel, new_id) is not None:
                return self._group(session, new_id)
            row = session.get(MovementModel, movement_id)
            if row is None:
                raise TreasuryNotFoundError("Mouvement introuvable.")
            if row.status != "VALIDATED" or row.reverses_id is not None:
                raise TreasuryConflictError(
                    "Seul un mouvement validé peut être corrigé, une seule fois.", "treasury_not_reversible"
                )
            if row.source_type == "sales_payment":
                raise TreasuryConflictError(
                    "Annulez le paiement dans Ventes : la Trésorerie suivra.", "treasury_cancel_in_sales"
                )
            rows = session.scalars(
                select(MovementModel).where(MovementModel.group_id == row.group_id)
            ).all()
            if session.scalar(
                select(func.count()).select_from(MovementModel).where(
                    MovementModel.reverses_id.in_([r.id for r in rows]), MovementModel.status != "REJECTED"
                )
            ):
                raise TreasuryConflictError("Ce mouvement est déjà corrigé.", "treasury_already_reversed")
            waiting = any(
                r.direction == "IN" and self._over(session, "approval", r.currency, r.amount_minor)
                for r in rows
            )
            inverse = [
                self._reversal(actor, r, new_id if index == 0 else str(uuid.uuid4()), new_id, reason,
                               "PENDING" if waiting else "VALIDATED")
                for index, r in enumerate(sorted(rows, key=lambda r: r.id != movement_id))
            ]
            session.add_all(inverse)
            session.flush()
            result = self._dicts(session, inverse)
        self._log_action(actor.username, "TREASURY_REVERSAL", movement_id, {"reason": reason})
        self._publish(inverse)
        return result

    def _reversal(
        self, actor: User | None, row: MovementModel, new_id: str, group_id: str, reason: str, status: str
    ) -> MovementModel:
        return self._row(
            actor, id=new_id, group_id=group_id, account_id=row.account_id,
            direction="IN" if row.direction == "OUT" else "OUT", amount_minor=row.amount_minor,
            currency=row.currency, movement_date=self._clock().date(), reason=f"Correction : {reason}"[:500],
            category=row.category, counterparty=row.counterparty, counterparty_id=row.counterparty_id,
            status=status, source_type=row.source_type, source_id=row.source_id,
            settled_minor=row.settled_minor, settled_currency=row.settled_currency, reverses_id=row.id,
        )

    def attachment(self, movement_id: str) -> tuple[str, str, bytes]:
        with self._sessions() as session:
            row = session.get(MovementModel, movement_id)
            found = None
            if row is not None and row.attachment_id is not None:
                found = session.get(AttachmentModel, row.attachment_id)
            if found is None:
                raise TreasuryNotFoundError("Justificatif introuvable.")
            return found.filename, found.content_type, found.data

    def movements(
        self,
        *,
        date_from: date | None = None,
        date_to: date | None = None,
        account_id: str | None = None,
        category: str | None = None,
        person: str | None = None,
        status: str | None = None,
    ) -> dict[str, Any]:
        """« Où part l'argent ». Totaux : mouvements validés, hors transferts internes, par devise."""
        m = MovementModel
        query = select(m).order_by(m.movement_date.desc(), m.created_at.desc())
        if date_from is not None:
            query = query.where(m.movement_date >= date_from)
        if date_to is not None:
            query = query.where(m.movement_date <= date_to)
        for column, value in ((m.account_id, account_id), (m.category, category), (m.status, status)):
            if value is not None:
                query = query.where(column == value)
        if person:
            needle = person.strip().lower()
            query = query.where(
                func.lower(m.counterparty).contains(needle, autoescape=True)
                | func.lower(m.created_by).contains(needle, autoescape=True)
            )
        with self._sessions() as session:
            rows = session.scalars(query).all()
            items = self._dicts(session, rows)
        totals: dict[str, list[int]] = {}
        groups: dict[str, dict[tuple[str, str], int]] = {"category": {}, "person": {}}
        for row in rows:
            if row.status != "VALIDATED" or row.category == "transfert":
                continue
            # Une correction diminue le côté d'origine au lieu de gonfler l'autre.
            out_side = (row.direction == "OUT") != (row.reverses_id is not None)
            sign = -1 if row.reverses_id is not None else 1
            totals.setdefault(row.currency, [0, 0])[int(out_side)] += sign * row.amount_minor
            if out_side:
                for name, label in (("category", row.category), ("person", row.counterparty)):
                    key = (label, row.currency)
                    groups[name][key] = groups[name].get(key, 0) + sign * row.amount_minor
        return {
            "items": items,
            "totals": [
                {"currency": c, "received": money(v[0]), "spent": money(v[1])} for c, v in sorted(totals.items())
            ],
            **{
                f"by_{name}": [
                    {"label": label, "currency": currency, "amount": money(value)}
                    for (label, currency), value in sorted(values.items(), key=lambda kv: -kv[1])
                    if value
                ]
                for name, values in groups.items()
            },
        }

    # ------------------------------------------------------------------ encaissements de Ventes
    def sync_receipts(
        self,
        source: Sequence[Mapping[str, Any]],
        actor: User | None = None,
        actor_payment_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """Crée ou annule les mouvements manquants (rejouable) ; rend les encaissements à affecter."""
        with self._sessions() as session:
            accounts = session.scalars(select(AccountModel).where(AccountModel.is_active)).all()
            known = self._sales_rows(session)
        receipts = [Receipt(**row) for row in source]
        todo: list[tuple[Receipt, str]] = []
        waiting: list[Receipt] = []
        cancel: list[Receipt] = []
        for receipt in receipts:
            if receipt.cancelled:
                if receipt.payment_id in known and len(known[receipt.payment_id]) == 1:
                    cancel.append(receipt)
            elif receipt.payment_id not in known:
                kinds = METHOD_KINDS.get(receipt.method, ())
                fits = [a for a in accounts if a.kind in kinds and a.currency == receipt.currency]
                if len(fits) == 1:
                    todo.append((receipt, fits[0].id))
                else:
                    waiting.append(receipt)
        if todo or cancel:
            with self._write() as session:
                known = self._sales_rows(session)
                for receipt, account_id in todo:
                    if receipt.payment_id not in known:
                        who = actor if receipt.payment_id == actor_payment_id else None
                        session.add(self._receipt_row(who, receipt, account_id))
                for receipt in cancel:
                    rows = known.get(receipt.payment_id, [])
                    if len(rows) == 1:
                        who = actor if receipt.payment_id == actor_payment_id else None
                        ident = str(uuid.uuid4())
                        session.add(self._reversal(who, rows[0], ident, ident,
                                                   "paiement annulé dans Ventes", "VALIDATED"))
        return [
            {
                "payment_id": r.payment_id, "customer_name": r.customer_name, "amount": f"{r.amount:.2f}",
                "currency": r.currency, "method": r.method, "payment_date": r.payment_date.isoformat(),
                "reference": r.reference,
            }
            for r in waiting
        ]

    @staticmethod
    def _sales_rows(session: Session) -> dict[str, list[MovementModel]]:
        found: dict[str, list[MovementModel]] = {}
        for row in session.scalars(select(MovementModel).where(MovementModel.source_type == "sales_payment")):
            found.setdefault(str(row.source_id), []).append(row)
        return found

    def _receipt_row(self, actor: User | None, receipt: Receipt, account_id: str) -> MovementModel:
        label = f"Encaissement {receipt.reference}" if receipt.reference else "Encaissement client"
        return self._row(
            actor, account_id=account_id, direction="IN", amount_minor=parse_amount(str(receipt.amount)),
            currency=receipt.currency, movement_date=receipt.payment_date, reason=label[:500],
            category="encaissement_client", counterparty=receipt.customer_name[:255],
            counterparty_id=receipt.customer_id, source_type="sales_payment", source_id=receipt.payment_id,
            source_key=f"sales:{receipt.payment_id}",
        )

    def assign_receipt(
        self, actor: User, source: Mapping[str, Any], account_id: str
    ) -> list[dict[str, Any]]:
        receipt = Receipt(**source)
        with self._write() as session:
            if receipt.payment_id in self._sales_rows(session):
                raise TreasuryConflictError("Cet encaissement est déjà affecté.", "treasury_already_assigned")
            account = self._account(session, account_id)
            if account.currency != receipt.currency or account.kind not in METHOD_KINDS.get(receipt.method, ()):
                raise TreasuryValidationError(
                    "Ce compte ne correspond pas au mode ou à la devise du paiement.", "treasury_wrong_account"
                )
            row = self._receipt_row(actor, receipt, account_id)
            session.add(row)
            session.flush()
            result = self._dicts(session, [row])
        self._log_action(actor.username, "TREASURY_RECEIPT_ASSIGNED", row.id, {"payment": receipt.payment_id})
        return result

    # ------------------------------------------------------------------ clôture du soir
    def _closing_dict(self, session: Session, c: ClosingModel) -> dict[str, Any]:
        difference = c.counted_minor - c.expected_minor
        return {
            "id": c.id, "account_id": c.account_id,
            "account_name": session.get_one(AccountModel, c.account_id).name,
            "closing_date": c.closing_date.isoformat(), "currency": c.currency,
            "expected": money(c.expected_minor), "counted": money(c.counted_minor),
            "difference": money(difference), "counted_by": c.counted_by,
            "explanation": c.explanation, "explained_by": c.explained_by,
            "status": "TO_EXPLAIN" if difference and c.explanation is None else "CLOSED",
        }

    def closings(self, actor: User) -> list[dict[str, Any]]:
        query = select(ClosingModel).order_by(ClosingModel.created_at.desc()).limit(200)
        if not self.can(actor, "tresorerie.report"):
            query = query.where(ClosingModel.counted_by_id == actor.id)
        with self._sessions() as session:
            return [self._closing_dict(session, c) for c in session.scalars(query)]

    def close(self, actor: User, closing_id: str, account_id: str, counted: str) -> dict[str, Any]:
        """Le compté est enregistré AVANT que l'attendu soit montré, et ne se modifie plus."""
        minor = parse_amount(counted, zero=True)
        today = self._clock().date()
        with self._write() as session:
            existing = session.get(ClosingModel, closing_id)
            if existing is not None:
                return self._closing_dict(session, existing)
            account = self._account(session, account_id)
            previous = session.scalars(select(ClosingModel).where(ClosingModel.account_id == account_id)).all()
            if any(c.closing_date == today for c in previous):
                raise TreasuryConflictError("Ce compte est déjà clôturé aujourd'hui.", "treasury_closing_exists")
            if any(c.counted_minor != c.expected_minor and c.explanation is None for c in previous):
                raise TreasuryConflictError(
                    "Expliquez d'abord l'écart de la clôture précédente.", "treasury_closing_unexplained"
                )
            closing = ClosingModel(
                id=closing_id, account_id=account_id, closing_date=today, currency=account.currency,
                expected_minor=self._balance(session, account_id), counted_minor=minor,
                counted_by=actor.username, counted_by_id=actor.id, created_at=self._clock(),
            )
            session.add(closing)
            session.flush()
            result = self._closing_dict(session, closing)
        self._log_action(actor.username, "TREASURY_CLOSING", closing_id,
                         {"counted": result["counted"], "difference": result["difference"]})
        return result

    def explain(self, actor: User, closing_id: str, explanation: str) -> dict[str, Any]:
        explanation = _text(explanation, "Explication")[:500]
        row: MovementModel | None = None
        with self._write() as session:
            closing = session.get(ClosingModel, closing_id)
            if closing is None or (
                closing.counted_by_id != actor.id and not self.can(actor, "tresorerie.approve")
            ):
                raise TreasuryNotFoundError("Clôture introuvable.")
            difference = closing.counted_minor - closing.expected_minor
            if not difference or closing.explanation is not None:
                raise TreasuryConflictError("Aucun écart à expliquer.", "treasury_nothing_to_explain")
            closing.explanation, closing.explained_by = explanation, actor.username
            # Un manque au-dessus du seuil ne passe pas sans une seconde personne.
            waiting = difference < 0 and self._over(session, "approval", closing.currency, -difference)
            row = self._row(
                actor, account_id=closing.account_id, direction="IN" if difference > 0 else "OUT",
                amount_minor=abs(difference), currency=closing.currency, movement_date=closing.closing_date,
                reason=f"Écart de caisse : {explanation}"[:500], category="ecart_caisse",
                counterparty=closing.counted_by, status="PENDING" if waiting else "VALIDATED",
                source_type="closing", source_id=closing.id, source_key=f"closing:{closing.id}",
            )
            session.add(row)
            session.flush()
            result = self._closing_dict(session, closing)
        self._log_action(actor.username, "TREASURY_GAP_EXPLAINED", closing_id, {"explanation": explanation})
        self._publish([row])
        return result
