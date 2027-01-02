"""Relevés (banque, mobile money) : lecture des valeurs, anti-doublon et rapprochement.

Le relevé ne crée ni ne modifie aucun mouvement. Les lignes sont conservées et le rapprochement est
recalculé à chaque lecture : une saisie faite après l'import est reconnue sans réimporter.
"""

from __future__ import annotations

import hashlib
import re
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import TYPE_CHECKING, Any

from sqlalchemy import select

from vorpal.core.security import User
from vorpal.modules.tresorerie.errors import TreasuryNotFoundError
from vorpal.modules.tresorerie.models import AccountModel, MovementModel, StatementLineModel

if TYPE_CHECKING:
    from vorpal.modules.tresorerie.service import TreasuryService

REFERENCE_DAYS, AMOUNT_DAYS = 7, 2
_FORMATS = ("%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%d/%m/%y")
_MONTH_FIRST = ("%m/%d/%Y", "%m-%d-%Y", "%m.%d.%Y", "%m/%d/%y")


def parse_date(raw: str, month_first: bool = False) -> date | None:
    words = raw.strip().replace("T", " ").split()
    if not words:
        return None
    for pattern in ("%Y-%m-%d", "%Y/%m/%d", *(_MONTH_FIRST if month_first else _FORMATS)):
        try:
            found = datetime.strptime(words[0], pattern).date()
        except ValueError:
            continue
        return found if 2000 <= found.year <= 2100 else None
    return None


def parse_money(raw: str) -> int | None:
    """Centièmes, signés. « 1 234,50 », « 1,234.50 », « (5) » et « 5 USD » sont acceptés."""
    value = re.sub(r"(?i)usd|cdf|fc|\$|\s|'", "", raw)
    negative = value.startswith(("-", "(")) or value.endswith("-")
    value = value.strip("()+-")
    if not re.fullmatch(r"\d[\d.,]*", value):
        return None
    mark = max(value.rfind("."), value.rfind(","))
    if mark >= 0:
        symbol = value[mark]
        other = "," if symbol == "." else "."
        # Un seul signe suivi de trois chiffres, ou répété : séparateur de milliers.
        decimal = value.count(symbol) == 1 and (other in value or len(value) - mark - 1 != 3)
        whole, cents = (value[:mark], value[mark + 1 :]) if decimal else (value, "")
        value = whole.replace(".", "").replace(",", "") + (f".{cents}" if cents else "")
    try:
        minor = Decimal(value).scaleb(2)
    except InvalidOperation:
        return None
    if minor != minor.to_integral_value() or minor > 10**15:
        return None
    return -int(minor) if negative else int(minor)


@dataclass(frozen=True)
class Line:
    date: date
    direction: str
    amount_minor: int
    reference: str
    description: str


def parse_rows(
    rows: Sequence[tuple[int, Mapping[str, str]]], currency: str, month_first: bool
) -> tuple[list[Line], list[dict[str, Any]]]:
    """``rows`` : (numéro de ligne du fichier, champ -> texte). Les lignes refusées sont rendues."""
    lines: list[Line] = []
    rejected: list[dict[str, Any]] = []
    for number, cells in rows:
        if not any(v.strip() for v in cells.values()):
            continue
        day = parse_date(cells.get("date", ""), month_first)
        reason = None
        signed: int | None = None
        if "amount" in cells:
            signed = parse_money(cells["amount"])
        else:
            debit, credit = cells.get("debit", "").strip(), cells.get("credit", "").strip()
            out = parse_money(debit) if debit not in ("", "-") else 0
            received = parse_money(credit) if credit not in ("", "-") else 0
            if out is not None and received is not None and not (out and received):
                signed = abs(received) - abs(out)
        found = cells.get("currency", "").strip().upper().replace("FC", "CDF")
        if day is None:
            reason = "date"
        elif not signed:
            reason = "amount"
        elif found and found != currency:
            reason = "currency"
        if reason or day is None or not signed:
            rejected.append({"line": number, "reason": reason})
            continue
        lines.append(
            Line(
                day, "IN" if signed > 0 else "OUT", abs(signed),
                cells.get("reference", "").strip()[:96], cells.get("description", "").strip()[:500],
            )
        )
    return lines, rejected


def _fingerprints(lines: Sequence[Line]) -> list[str]:
    """Deux lignes identiques d'un même fichier restent deux (rang) ; réimportées, elles ne doublent pas."""
    seen: dict[str, int] = {}
    result = []
    for line in lines:
        label = line.reference or line.description
        base = f"{line.date}|{line.direction}|{line.amount_minor}|{' '.join(label.casefold().split())}"
        seen[base] = seen.get(base, 0) + 1
        result.append(hashlib.sha256(f"{base}|{seen[base]}".encode()).hexdigest())
    return result


def _mentions(reference: str, movement: MovementModel) -> bool:
    if len(reference) < 4:
        return False
    text = f"{movement.reason} {movement.counterparty}"
    return re.search(rf"(?<![A-Za-z0-9]){re.escape(reference)}(?![A-Za-z0-9])", text, re.IGNORECASE) is not None


def match(
    lines: Sequence[StatementLineModel], movements: Sequence[MovementModel]
) -> dict[str, tuple[MovementModel, str]]:
    """Un mouvement ne sert qu'une fois : les références d'abord, puis montant et date la plus proche."""
    pairs: dict[str, tuple[MovementModel, str]] = {}
    used: set[str] = set()
    pool: dict[tuple[str, int], list[MovementModel]] = {}
    for m in movements:
        pool.setdefault((m.direction, m.amount_minor), []).append(m)
    for how, window in (("reference", REFERENCE_DAYS), ("date_amount", AMOUNT_DAYS)):
        # Les écarts de date les plus faibles sont attribués en premier.
        for gap in range(window + 1):
            for line in lines:
                if line.id in pairs:
                    continue
                for m in pool.get((line.direction, line.amount_minor), []):
                    if (
                        m.id not in used
                        and abs(m.movement_date - line.line_date) == timedelta(days=gap)
                        and (how == "date_amount" or _mentions(line.reference, m))
                    ):
                        pairs[line.id] = (m, how)
                        used.add(m.id)
                        break
    return pairs


def _line_dict(line: StatementLineModel) -> dict[str, Any]:
    return {
        "id": line.id, "date": line.line_date.isoformat(), "direction": line.direction,
        "amount": f"{Decimal(line.amount_minor).scaleb(-2):.2f}", "reference": line.reference,
        "description": line.description,
    }


class StatementBook:
    def __init__(self, treasury: TreasuryService) -> None:
        self._t = treasury

    def currency(self, account_id: str) -> str:
        with self._t._sessions() as session:
            return str(self._t._account(session, account_id).currency)

    def add(
        self, actor: User, account_id: str, filename: str,
        rows: Sequence[tuple[int, Mapping[str, str]]], month_first: bool,
    ) -> dict[str, Any]:
        lines, rejected = parse_rows(rows, self.currency(account_id), month_first)
        batch = str(uuid.uuid4())
        prints = _fingerprints(lines)
        with self._t._write() as session:
            known = set(
                session.scalars(
                    select(StatementLineModel.fingerprint).where(StatementLineModel.account_id == account_id)
                )
            )
            fresh = [
                StatementLineModel(
                    id=str(uuid.uuid4()), batch_id=batch, account_id=account_id, fingerprint=mark,
                    position=position, line_date=line.date, direction=line.direction,
                    amount_minor=line.amount_minor, reference=line.reference,
                    description=line.description, filename=filename[:160],
                    imported_by=actor.username, imported_at=self._t._clock(),
                )
                for position, (line, mark) in enumerate(zip(lines, prints, strict=True))
                if mark not in known
            ]
            session.add_all(fresh)
        if fresh:
            self._t._log_action(actor.username, "TREASURY_STATEMENT_IMPORT", batch,
                                {"account": account_id, "added": len(fresh)})
        return {
            "batch_id": batch if fresh else None, "added": len(fresh),
            "already_known": len(lines) - len(fresh), "rejected": rejected,
        }

    def remove(self, actor: User, batch_id: str) -> None:
        """Annule un import (mauvaise colonne, mauvais compte). Aucun mouvement n'est touché."""
        with self._t._write() as session:
            rows = session.scalars(
                select(StatementLineModel).where(StatementLineModel.batch_id == batch_id)
            ).all()
            if not rows:
                raise TreasuryNotFoundError("Import introuvable.")
            for row in rows:
                session.delete(row)
        self._t._log_action(actor.username, "TREASURY_STATEMENT_REMOVED", batch_id, {"removed": len(rows)})

    def reconcile(self, account_id: str) -> dict[str, Any]:
        with self._t._sessions() as session:
            if session.get(AccountModel, account_id) is None:
                raise TreasuryNotFoundError("Compte introuvable.")
            lines = session.scalars(
                select(StatementLineModel).where(StatementLineModel.account_id == account_id)
                .order_by(StatementLineModel.line_date, StatementLineModel.imported_at,
                          StatementLineModel.position)
            ).all()
            movements = session.scalars(
                select(MovementModel).where(
                    MovementModel.account_id == account_id, MovementModel.status != "REJECTED"
                ).order_by(MovementModel.movement_date, MovementModel.created_at)
            ).all()
            pairs = match(lines, movements)
            shown = {m["id"]: m for m in self._t._dicts(session, movements)}
        batches: dict[str, dict[str, Any]] = {}
        for line in lines:  # triées par date : la dernière vue borne la période
            batch = batches.setdefault(line.batch_id, {
                "id": line.batch_id, "filename": line.filename, "imported_by": line.imported_by,
                "imported_at": line.imported_at.isoformat(), "lines": 0,
                "period_start": line.line_date.isoformat(), "period_end": "",
            })
            batch["lines"] += 1
            batch["period_end"] = line.line_date.isoformat()
        used = {m.id for m, _ in pairs.values()}
        alone = {
            m.id: m for m in movements
            if m.id not in used and m.status == "VALIDATED"
            and any(b["period_start"] <= m.movement_date.isoformat() <= b["period_end"]
                    for b in batches.values())
        }
        # Une saisie et sa correction, toutes deux absentes du relevé, s'annulent.
        undone = {i for m in alone.values() if m.reverses_id in alone for i in (m.id, m.reverses_id)}
        return {
            "batches": sorted(batches.values(), key=lambda b: b["imported_at"], reverse=True),
            "matched": [
                {"line": _line_dict(x), "movement": shown[pairs[x.id][0].id], "by": pairs[x.id][1]}
                for x in lines if x.id in pairs
            ],
            "missing_in_vorpal": [_line_dict(x) for x in lines if x.id not in pairs],
            "missing_in_statement": [shown[i] for i in alone if i not in undone],
        }
