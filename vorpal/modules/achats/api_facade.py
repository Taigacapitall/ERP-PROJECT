"""Façade d'API des Achats (I1) : types simples en entrée, dictionnaires en sortie.

La Plateforme l'atteint par typage structurel (``module.api``) sans rien importer d'ici (R1).
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session, sessionmaker

from vorpal.core.money import Currency, Money
from vorpal.core.security import User
from vorpal.modules.achats.adapters.persistence import models as m
from vorpal.modules.achats.adapters.persistence.unit_of_work import SqlPurchaseUnitOfWork
from vorpal.modules.achats.domain.errors import PurchaseNotFoundError, PurchaseValidationError
from vorpal.modules.achats.domain.purchase_orders import PurchaseOrder, PurchaseOrderLine
from vorpal.modules.achats.domain.receipts import GoodsReceipt, GoodsReceiptLine
from vorpal.modules.achats.domain.supplier_invoices import SupplierInvoice
from vorpal.modules.achats.domain.suppliers import Supplier
from vorpal.modules.achats.services.invoice_records import SupplierInvoiceService
from vorpal.modules.achats.services.purchase_orders import PurchaseOrderService
from vorpal.modules.achats.services.receipts import GoodsReceiptService
from vorpal.modules.achats.services.suppliers import SupplierService
from vorpal.modules.achats.settings import PurchaseSettings

_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)  # aucun horodatage en base


@dataclass(frozen=True)
class Field:
    name: str
    kind: str
    ops: frozenset[str]
    sortable: bool = False
    choices: tuple[str, ...] = ()


@dataclass(frozen=True)
class Meta:
    version: int = 1
    updated_at: datetime = _EPOCH
    deleted_at: datetime | None = None


@dataclass(frozen=True)
class Versioned:
    entity: dict[str, Any]
    meta: Meta


@dataclass(frozen=True)
class Listed:
    versioned: Versioned
    key: tuple[Any, ...]


@dataclass(frozen=True)
class ListResult:
    items: list[Listed]
    has_more: bool


class _SqlList:
    """Lecture paginée par curseur (D3) d'une table ``achats_*``."""

    def __init__(
        self,
        factory: sessionmaker[Session],
        resource: str,
        model: Any,
        fields: dict[str, str],
        default_sort: tuple[tuple[str, bool], ...],
        convert: Callable[[str], dict[str, Any]],
    ) -> None:
        self._stamped = hasattr(model, "version")
        self.resource, self.default_sort = resource, default_sort
        self._factory, self._model, self._convert = factory, model, convert
        self._fields = {
            name: Field(name, kind, frozenset({"eq", "gte", "lte"} if kind == "date" else {"eq"}), True)
            for name, kind in fields.items()
        }

    def fields(self) -> dict[str, Field]:
        return self._fields

    def list(
        self,
        *,
        limit: int,
        sort: Sequence[tuple[str, bool]] = (),
        filters: Sequence[tuple[str, str, Any]] = (),
        after: Sequence[Any] | None = None,
        include_deleted: bool = False,
    ) -> ListResult:
        terms = list(sort) if sort else list(self.default_sort)
        if all(name != "id" for name, _ in terms):
            terms.append(("id", terms[-1][1]))

        def column(name: str) -> Any:
            return getattr(self._model, name)

        stmt = select(self._model)
        for name, op, value in filters:
            found = column(name)
            stmt = stmt.where(found >= value if op == "gte" else found <= value if op == "lte" else found == value)
        if after is not None:
            branches = []
            for i, (name, desc) in enumerate(terms):
                equal = [column(n) == after[j] for j, (n, _) in enumerate(terms[:i])]
                branches.append(and_(*equal, column(name) < after[i] if desc else column(name) > after[i]))
            stmt = stmt.where(or_(*branches))
        stmt = stmt.order_by(*(column(n).desc() if d else column(n).asc() for n, d in terms)).limit(limit + 1)
        with self._factory() as session:
            found_rows = []
            for row in session.scalars(stmt):
                meta = Meta()
                if self._stamped:
                    at = row.updated_at
                    meta = Meta(row.version, at if at.tzinfo else at.replace(tzinfo=UTC))
                found_rows.append((row.id, tuple(getattr(row, n) for n, _ in terms), meta))
        items = [Listed(Versioned(self._convert(ident), meta), key) for ident, key, meta in found_rows[:limit]]
        return ListResult(items, len(found_rows) > limit)


def supplier_dict(s: Supplier) -> dict[str, Any]:
    return {
        "id": s.id, "name": s.name, "nif": s.nif, "rccm": s.partner.rccm, "address": s.partner.address,
        "payment_terms_days": s.payment_terms_days, "preferred_currency": s.preferred_currency.value,
        "is_active": s.is_active,
    }


def order_dict(o: PurchaseOrder) -> dict[str, Any]:
    totals = o.totals()
    return {
        "id": o.id, "number": o.number, "supplier_id": o.supplier_id, "order_date": o.order_date,
        "currency": o.currency.value, "status": o.status.value, "notes": o.notes,
        "total_ht": totals.total_ht.amount, "total_vat": totals.total_vat.amount,
        "total_ttc": totals.total_ttc.amount,
        "lines": [
            {
                "line_id": x.line_id, "item_code": x.item_code, "designation": x.designation,
                "quantity_ordered": x.quantity_ordered, "quantity_received": x.quantity_received,
                "unit_price_ht": x.unit_price_ht.amount, "vat_rate": x.vat_rate,
                "discount_rate": x.discount_rate, "stocked": x.stocked, "vat_code": x.vat_code,
            }
            for x in o.lines
        ],
    }


def receipt_dict(r: GoodsReceipt) -> dict[str, Any]:
    return {
        "id": r.id, "number": r.number, "purchase_order_id": r.purchase_order_id,
        "supplier_id": r.supplier_id, "receipt_date": r.receipt_date, "currency": r.currency.value,
        "status": r.status.value,
        "lines": [{"order_line_id": x.order_line_id, "quantity": x.quantity_received} for x in r.lines],
    }


def invoice_dict(i: SupplierInvoice) -> dict[str, Any]:
    return {
        "id": i.id, "supplier_id": i.supplier_id, "purchase_order_id": i.purchase_order_id,
        "reference": i.reference, "invoice_date": i.invoice_date, "due_date": i.due_date,
        "currency": i.currency.value, "status": i.status.value, "total_ht": i.total_ht,
        "total_vat": i.total_vat, "total_ttc": i.total_ttc,
        "lines": [{"order_line_id": x.order_line_id, "quantity": x.quantity} for x in i.lines],
    }


# (devise, entrepôt, [(article, quantité)]) : lève si la réception ne pourrait pas entrer en stock.
ReceiptGuard = Callable[[str, str, list[tuple[str, Decimal]]], None]


class AchatsApi:
    def __init__(
        self,
        sessions: sessionmaker[Session],
        suppliers: SupplierService,
        orders: PurchaseOrderService,
        receipts: GoodsReceiptService,
        invoices: SupplierInvoiceService,
        settings: PurchaseSettings,
    ) -> None:
        self._settings = settings
        self._sessions = sessions
        self._suppliers, self._orders, self._receipts, self._invoices = suppliers, orders, receipts, invoices

    def _uow(self) -> SqlPurchaseUnitOfWork:
        return SqlPurchaseUnitOfWork(self._sessions)

    def list_port(self, resource: str) -> _SqlList:
        model, fields, sort = {
            "purchase_suppliers": (m.SupplierModel, {"id": "id", "name": "string"}, (("name", False),)),
            "purchase_orders": (
                m.PurchaseOrderModel,
                {"id": "id", "order_date": "date", "status": "string", "supplier_id": "string"},
                (("order_date", True),),
            ),
            "purchase_invoices": (
                m.SupplierInvoiceModel,
                {"id": "id", "invoice_date": "date", "status": "string", "supplier_id": "string"},
                (("invoice_date", True),),
            ),
        }[resource]
        convert = {
            "purchase_suppliers": self.supplier,
            "purchase_orders": self.order,
            "purchase_invoices": self.invoice,
        }[resource]
        return _SqlList(self._sessions, resource, model, fields, sort, convert)

    def supplier(self, supplier_id: str) -> dict[str, Any]:
        with self._uow() as uow:
            found = uow.suppliers.get(supplier_id)
        if found is None:
            raise PurchaseNotFoundError(f"Fournisseur '{supplier_id}' introuvable.")
        return supplier_dict(found)

    def order(self, order_id: str) -> dict[str, Any]:
        with self._uow() as uow:
            found = uow.purchase_orders.get(order_id)
        if found is None:
            raise PurchaseNotFoundError(f"Bon de commande '{order_id}' introuvable.")
        return order_dict(found)

    def invoice(self, invoice_id: str) -> dict[str, Any]:
        with self._uow() as uow:
            found = uow.supplier_invoices.get(invoice_id)
        if found is None:
            raise PurchaseNotFoundError(f"Facture fournisseur '{invoice_id}' introuvable.")
        return invoice_dict(found)

    def create_supplier(
        self, actor: User, *, supplier_id: str, name: str, nif: str | None, payment_terms_days: int, currency: str
    ) -> dict[str, Any]:
        return supplier_dict(
            self._suppliers.create_supplier(
                actor, supplier_id, name, nif=nif, payment_terms_days=payment_terms_days,
                preferred_currency=Currency(currency),
            )
        )

    def set_supplier_active(self, actor: User, supplier_id: str, active: bool) -> dict[str, Any]:
        return supplier_dict(self._suppliers.set_active_status(actor, supplier_id, active))

    def create_order(
        self, actor: User, *, order_id: str, supplier_id: str, order_date: date, currency: str | None,
        lines: list[dict[str, Any]],
    ) -> dict[str, Any]:
        chosen = Currency(currency or self.supplier(supplier_id)["preferred_currency"])
        rates = [self._vat(line) for line in lines]
        built = [
            PurchaseOrderLine(
                f"{order_id}-{index}", line["item_code"], line["designation"], Decimal(line["quantity"]),
                Money(Decimal(line["unit_price_ht"]), chosen), rates[index - 1],
                vat_code=line.get("vat_code"),
                stocked=bool(line.get("stocked", True)),
            )
            for index, line in enumerate(lines, 1)
        ]
        return order_dict(
            self._orders.create_order(actor, order_id, supplier_id, order_date, currency=chosen, lines=built)
        )

    def _vat(self, line: dict[str, Any]) -> Decimal:
        """Taux de la ligne : celui du choix configuré, sinon le taux envoyé (16 % par défaut)."""
        code, sent = line.get("vat_code"), line.get("vat_rate")
        if code is None:
            return Decimal(sent) if sent is not None else self._settings.default_vat_rate
        choice = next((c for c in self._settings.vat_choices if c.code == code), None)
        if choice is None:
            raise PurchaseValidationError(f"Choix de TVA inconnu : '{code}'.")
        if sent is not None and Decimal(sent) != choice.rate:
            raise PurchaseValidationError("Le taux envoyé contredit le choix de TVA.")
        return choice.rate

    def vat_options(self) -> dict[str, Any]:
        """Choix configurés et préremplissage : dernière saisie par article et par fournisseur."""
        order, line = m.PurchaseOrderModel, m.PurchaseOrderLineModel
        stmt = (
            select(order.supplier_id, line.item_code, line.vat_code)
            .join(line, line.purchase_order_id == order.id)
            .where(line.vat_code.is_not(None))
            .order_by(order.order_date.desc(), order.number.desc(), line.line_id)
            .limit(1000)
        )
        items: dict[str, str] = {}
        suppliers: dict[str, str] = {}
        with self._sessions() as session:
            for supplier_id, item_code, code in session.execute(stmt):
                if code is not None:
                    items.setdefault(item_code.upper(), code)
                    suppliers.setdefault(supplier_id, code)
        return {
            "vat_status": "A_VALIDER",
            "vat_choices": [
                {"code": c.code, "rate": c.rate, "label_fr": c.label_fr, "label_en": c.label_en}
                for c in self._settings.vat_choices
            ],
            "item_vat": items,
            "supplier_vat": suppliers,
        }

    def order_action(self, actor: User, order_id: str, action: str) -> dict[str, Any]:
        run = self._orders.confirm_order if action == "confirm" else self._orders.cancel_order
        return order_dict(run(actor, order_id))

    def receive(
        self, actor: User, order_id: str, *, receipt_id: str, receipt_date: date, lines: list[dict[str, str]],
        guard: ReceiptGuard | None = None,
    ) -> dict[str, Any]:
        """Crée puis valide la réception. Rejouable : un brouillon resté après une coupure est repris."""
        with self._uow() as uow:
            receipt = uow.goods_receipts.get(receipt_id)
        # Contrôle avant toute écriture ; une réception déjà validée se rejoue sans contrôle.
        if guard is not None and (receipt is None or receipt.status.value == "DRAFT"):
            self._check(order_id, lines if receipt is None else receipt_dict(receipt)["lines"], guard)
        if receipt is None:
            order = self.order(order_id)
            known = {line["line_id"]: line for line in order["lines"]}
            built = []
            for index, line in enumerate(lines, 1):
                source = known.get(line["order_line_id"])
                if source is None:
                    raise PurchaseNotFoundError(f"Ligne de commande inconnue : '{line['order_line_id']}'.")
                built.append(
                    GoodsReceiptLine(
                        f"{receipt_id}-{index}", source["line_id"], source["item_code"], source["designation"],
                        Decimal(line["quantity"]),
                        Money(source["unit_price_ht"], Currency(order["currency"])),
                    )
                )
            receipt = self._receipts.create_receipt(actor, receipt_id, order_id, receipt_date, lines=built)
        if receipt.purchase_order_id != order_id:
            raise PurchaseNotFoundError(f"Reception '{receipt_id}' rattachee a une autre commande.")
        if receipt.status.value == "DRAFT":
            receipt = self._receipts.validate_receipt(actor, receipt_id)
        return receipt_dict(receipt)

    def _check(self, order_id: str, lines: Sequence[dict[str, Any]], guard: ReceiptGuard) -> None:
        order = self.order(order_id)
        known = {line["line_id"]: line for line in order["lines"]}
        goods = [
            (source["item_code"], Decimal(line["quantity"]))
            for line in lines
            if (source := known.get(line["order_line_id"])) is not None and source["stocked"]
        ]
        guard(order["currency"], "MAIN", goods)

    def record_invoice(
        self, actor: User, *, invoice_id: str, purchase_order_id: str, reference: str, invoice_date: date,
        due_date: date | None, lines: list[dict[str, str | None]],
    ) -> dict[str, Any]:
        return invoice_dict(
            self._invoices.record(
                actor, invoice_id=invoice_id, purchase_order_id=purchase_order_id, reference=reference,
                invoice_date=invoice_date, due_date=due_date,
                lines=[(str(x["order_line_id"]), str(x["quantity"]), x.get("unit_price_ht")) for x in lines],
            )
        )

    def cancel_invoice(self, actor: User, invoice_id: str) -> dict[str, Any]:
        return invoice_dict(self._invoices.cancel(actor, invoice_id))

    def recorded_invoices(self) -> list[dict[str, Any]]:
        """Factures fournisseurs non annulées, avec le nom du fournisseur (pour la Trésorerie)."""
        i, s = m.SupplierInvoiceModel, m.SupplierModel
        stmt = (
            select(i.id, i.reference, i.supplier_id, s.name, i.currency, i.total_ttc, i.due_date)
            .join(s, i.supplier_id == s.id).where(i.status == "RECORDED").order_by(i.due_date, i.id)
        )
        with self._sessions() as session:
            return [
                {
                    "id": row[0], "reference": row[1], "supplier_id": row[2], "supplier_name": row[3],
                    "currency": row[4], "total_ttc": row[5], "due_date": row[6],
                }
                for row in session.execute(stmt)
            ]

    def debts(self) -> dict[str, Any]:
        """Dettes par fournisseur et par devise : jamais d'addition entre devises."""
        i, s = m.SupplierInvoiceModel, m.SupplierModel
        sums: dict[tuple[str, str, str], Decimal] = {}
        with self._sessions() as session:
            stmt = select(s.id, s.name, i.currency, i.total_ttc).join(i, i.supplier_id == s.id).where(
                i.status == "RECORDED"
            )
            for supplier_id, name, currency, total in session.execute(stmt):
                key = (name, supplier_id, currency)
                sums[key] = sums.get(key, Decimal("0")) + total
        return {
            "items": [
                {"supplier_id": supplier_id, "supplier_name": name, "currency": currency, "total_ttc": total}
                for (name, supplier_id, currency), total in sorted(sums.items())
            ]
        }
