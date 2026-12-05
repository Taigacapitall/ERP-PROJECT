"""Lecture paginee SQL (D3) : pagination par curseur (keyset), filtres types, tri sur colonnes autorisees.

Securite : les noms de colonnes viennent exclusivement des tables `_Field.column` declarees ici ; les
valeurs sont toujours des parametres liees. Rien de ce que fournit le client n'atteint le SQL en tant que
fragment. Les listes ne chargent que la page demandee (+1 element) et leurs lignes enfants en une requete.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any, Generic, TypeVar, cast

from sqlalchemy import ColumnElement, and_, or_, select
from sqlalchemy.orm import Session, sessionmaker

from vorpal.core import Currency
from vorpal.modules.ventes.adapters.persistence.mappers import (
    customer_from_model,
    invoice_from_model,
    payment_from_model,
)
from vorpal.modules.ventes.adapters.persistence.models import (
    CustomerModel,
    InvoiceLineModel,
    PaymentAllocationModel,
    PaymentModel,
    SalesInvoiceModel,
)
from vorpal.modules.ventes.adapters.persistence.sync import meta_of
from vorpal.modules.ventes.domain.customers import Customer
from vorpal.modules.ventes.domain.errors import SalesValidationError
from vorpal.modules.ventes.domain.invoices import InvoiceStatus, SalesInvoice
from vorpal.modules.ventes.domain.payments import Payment, PaymentMethod, PaymentStatus
from vorpal.modules.ventes.ports.queries import (
    KIND_BOOL,
    KIND_DATE,
    KIND_DATETIME,
    KIND_ENUM,
    KIND_ID,
    KIND_STRING,
    MAX_IN_VALUES,
    MAX_LIMIT,
    OP_CONTAINS,
    OP_EQ,
    OP_GT,
    OP_GTE,
    OP_IN,
    OP_LT,
    OP_LTE,
    OP_NE,
    OP_STARTSWITH,
    FieldInfo,
    FilterValue,
    KeyValue,
    ListedItem,
    ListQueries,
    ListResult,
    SalesQueries,
)
from vorpal.modules.ventes.ports.versioning import Versioned

T = TypeVar("T")

_EQ_OPS = frozenset({OP_EQ, OP_NE, OP_IN})
_TEXT_OPS = frozenset({OP_EQ, OP_NE, OP_IN, OP_CONTAINS, OP_STARTSWITH})
_RANGE_OPS = frozenset({OP_EQ, OP_GT, OP_GTE, OP_LT, OP_LTE})
_ID = "id"


@dataclass(frozen=True)
class _Field:
    info: FieldInfo
    column: Any


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _like_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _check_value(info: FieldInfo, value: object) -> None:
    kind = info.kind
    ok: bool
    if kind in (KIND_ID, KIND_STRING):
        ok = isinstance(value, str) and 0 < len(value) <= 200
    elif kind == KIND_ENUM:
        ok = isinstance(value, str) and value in info.choices
    elif kind == KIND_DATE:
        ok = isinstance(value, date) and not isinstance(value, datetime)
    elif kind == KIND_DATETIME:
        ok = isinstance(value, datetime)
    elif kind == KIND_BOOL:
        ok = isinstance(value, bool)
    else:
        ok = False
    if not ok:
        raise SalesValidationError(f"Valeur invalide pour le champ '{info.name}'.")


class _SqlListQueries(ListQueries[T], Generic[T]):
    def __init__(
        self,
        session_factory: sessionmaker[Session],
        *,
        resource: str,
        label: str,
        model: Any,
        fields: Sequence[_Field],
        default_sort: tuple[tuple[str, bool], ...],
        hydrate: Callable[[Session, Sequence[Any]], list[T]],
    ) -> None:
        self._factory = session_factory
        self.resource = resource
        self.default_sort = default_sort
        self._label = label
        self._model = model
        self._fields: dict[str, _Field] = {f.info.name: f for f in fields}
        self._hydrate = hydrate

    def fields(self) -> Mapping[str, FieldInfo]:
        return {name: f.info for name, f in self._fields.items()}

    # ------------------------------------------------------------------ validation
    def _normalise_sort(self, sort: Sequence[tuple[str, bool]]) -> list[tuple[str, bool]]:
        terms = list(sort) if sort else list(self.default_sort)
        seen: set[str] = set()
        for name, _desc in terms:
            field = self._fields.get(name)
            if field is None or not field.info.sortable:
                raise SalesValidationError(f"Tri interdit sur '{name}'.")
            if name in seen:
                raise SalesValidationError(f"Champ de tri repete : '{name}'.")
            seen.add(name)
        if _ID not in seen:  # departage deterministe (id unique), dans le sens du dernier critere
            terms.append((_ID, terms[-1][1]))
        return terms

    def _condition(self, name: str, op: str, value: object) -> ColumnElement[bool]:
        field = self._fields.get(name)
        if field is None:
            raise SalesValidationError(f"Filtre interdit sur '{name}'.")
        info = field.info
        if op not in info.ops:
            raise SalesValidationError(f"Operateur '{op}' interdit sur '{name}'.")
        column = field.column
        if op == OP_IN:
            if not isinstance(value, tuple | list) or not 0 < len(value) <= MAX_IN_VALUES:
                raise SalesValidationError(f"Filtre 'in' invalide sur '{name}'.")
            for item in value:
                _check_value(info, item)
            return _cond(column.in_([_bind(info, v) for v in value]))
        _check_value(info, value)
        bound = _bind(info, value)
        if op == OP_EQ:
            return _cond(column == bound)
        if op == OP_NE:
            return _cond(column != bound)
        if op == OP_GT:
            return _cond(column > bound)
        if op == OP_GTE:
            return _cond(column >= bound)
        if op == OP_LT:
            return _cond(column < bound)
        if op == OP_LTE:
            return _cond(column <= bound)
        text = _like_escape(str(bound))
        if op == OP_CONTAINS:
            return _cond(column.ilike(f"%{text}%", escape="\\"))
        if op == OP_STARTSWITH:
            return _cond(column.ilike(f"{text}%", escape="\\"))
        raise SalesValidationError(f"Operateur inconnu : '{op}'.")

    def _keyset(self, terms: list[tuple[str, bool]], after: Sequence[object]) -> ColumnElement[bool]:
        if len(after) != len(terms):
            raise SalesValidationError("Curseur incoherent avec le tri demande.")
        branches: list[ColumnElement[bool]] = []
        for i, (name, desc) in enumerate(terms):
            field = self._fields[name]
            _check_value(field.info, after[i])
            equal = [self._fields[terms[j][0]].column == _bind(self._fields[terms[j][0]].info, after[j]) for j in range(i)]
            bound = _bind(field.info, after[i])
            step = field.column < bound if desc else field.column > bound
            branches.append(and_(*equal, step))
        return or_(*branches)

    # ------------------------------------------------------------------ lecture
    def list(
        self,
        *,
        limit: int,
        sort: Sequence[tuple[str, bool]] = (),
        filters: Sequence[tuple[str, str, FilterValue]] = (),
        after: Sequence[KeyValue] | None = None,
        include_deleted: bool = False,
    ) -> ListResult[T]:
        if not 1 <= limit <= MAX_LIMIT:
            raise SalesValidationError(f"La limite doit etre comprise entre 1 et {MAX_LIMIT}.")
        terms = self._normalise_sort(sort)
        conditions = [self._condition(n, o, v) for n, o, v in filters]
        if not include_deleted:
            conditions.append(self._model.deleted_at.is_(None))
        if after is not None:
            conditions.append(self._keyset(terms, after))
        order = [self._fields[n].column.desc() if d else self._fields[n].column.asc() for n, d in terms]
        stmt = select(self._model).where(*conditions).order_by(*order).limit(limit + 1)
        with self._factory() as session:
            rows = list(session.scalars(stmt).all())
            has_more = len(rows) > limit
            rows = rows[:limit]
            entities = self._hydrate(session, rows)
            items = tuple(
                ListedItem(
                    versioned=Versioned(entity=entity, meta=meta_of(row)),
                    key=tuple(_key_value(self._fields[n].info, getattr(row, self._fields[n].column.key)) for n, _ in terms),
                )
                for row, entity in zip(rows, entities, strict=True)
            )
        return ListResult(items=items, has_more=has_more)

    def get_versioned(self, entity_id: str) -> Versioned[T] | None:
        with self._factory() as session:
            row = session.get(self._model, entity_id)
            if row is None or row.deleted_at is not None:
                return None
            entity = self._hydrate(session, [row])[0]
            return Versioned(entity=entity, meta=meta_of(row))


def _cond(expression: Any) -> ColumnElement[bool]:
    return cast("ColumnElement[bool]", expression)


def _bind(info: FieldInfo, value: object) -> Any:
    if info.kind == KIND_DATETIME and isinstance(value, datetime):
        return _utc(value)
    return value


def _key_value(info: FieldInfo, value: Any) -> KeyValue:
    if info.kind == KIND_DATETIME and isinstance(value, datetime):
        return _utc(value)
    return cast("KeyValue", value)


# ---------------------------------------------------------------------- champs par ressource
def _f(name: str, kind: str, ops: frozenset[str], column: Any, *, sortable: bool = False, choices: tuple[str, ...] = ()) -> _Field:
    return _Field(FieldInfo(name, kind, ops, sortable, choices), column)


_CURRENCIES = tuple(currency.value for currency in Currency)


def _hydrate_customers(_session: Session, rows: Sequence[Any]) -> list[Customer]:
    return [customer_from_model(row) for row in rows]


def _hydrate_invoices(session: Session, rows: Sequence[Any]) -> list[SalesInvoice]:
    ids = [row.id for row in rows]
    by_invoice: dict[str, list[InvoiceLineModel]] = {i: [] for i in ids}
    if ids:
        for line in session.scalars(select(InvoiceLineModel).where(InvoiceLineModel.invoice_id.in_(ids))).all():
            by_invoice[line.invoice_id].append(line)
    return [invoice_from_model(row, by_invoice[row.id]) for row in rows]


def _hydrate_payments(session: Session, rows: Sequence[Any]) -> list[Payment]:
    ids = [row.id for row in rows]
    by_payment: dict[str, list[PaymentAllocationModel]] = {i: [] for i in ids}
    if ids:
        stmt = select(PaymentAllocationModel).where(PaymentAllocationModel.payment_id.in_(ids))
        for alloc in session.scalars(stmt.order_by(PaymentAllocationModel.id.asc())).all():
            by_payment[alloc.payment_id].append(alloc)
    return [payment_from_model(row, by_payment[row.id]) for row in rows]


def build_sales_queries(session_factory: sessionmaker[Session]) -> SalesQueries:
    """Construit les lectures paginees de Ventes. Montants : ni filtre ni tri (texte sous SQLite)."""
    id_ops = _EQ_OPS
    customers = _SqlListQueries(
        session_factory,
        resource="customers",
        label="Client",
        model=CustomerModel,
        fields=[
            _f("id", KIND_ID, id_ops, CustomerModel.id, sortable=True),
            _f("name", KIND_STRING, _TEXT_OPS, CustomerModel.name, sortable=True),
            _f("nif", KIND_STRING, _TEXT_OPS, CustomerModel.nif),
            _f("is_active", KIND_BOOL, frozenset({OP_EQ}), CustomerModel.is_active),
            _f("preferred_currency", KIND_ENUM, _EQ_OPS, CustomerModel.preferred_currency, choices=_CURRENCIES),
            _Field(FieldInfo("updated_at", KIND_DATETIME, _RANGE_OPS, True), CustomerModel.updated_at),
        ],
        default_sort=(("name", False),),
        hydrate=_hydrate_customers,
    )
    invoices = _SqlListQueries(
        session_factory,
        resource="invoices",
        label="Facture",
        model=SalesInvoiceModel,
        fields=[
            _f("id", KIND_ID, id_ops, SalesInvoiceModel.id, sortable=True),
            _f("number", KIND_STRING, _TEXT_OPS, SalesInvoiceModel.number),
            _f("customer_id", KIND_ID, id_ops, SalesInvoiceModel.customer_id),
            _f("status", KIND_ENUM, _EQ_OPS, SalesInvoiceModel.status, choices=tuple(s.value for s in InvoiceStatus)),
            _f("invoice_type", KIND_ENUM, _EQ_OPS, SalesInvoiceModel.invoice_type, choices=("vente", "avoir")),
            _f("currency", KIND_ENUM, _EQ_OPS, SalesInvoiceModel.currency, choices=_CURRENCIES),
            _f("invoice_date", KIND_DATE, _RANGE_OPS, SalesInvoiceModel.invoice_date, sortable=True),
            _f("due_date", KIND_DATE, _RANGE_OPS, SalesInvoiceModel.due_date, sortable=True),
            _Field(FieldInfo("updated_at", KIND_DATETIME, _RANGE_OPS, True), SalesInvoiceModel.updated_at),
        ],
        default_sort=(("invoice_date", True),),
        hydrate=_hydrate_invoices,
    )
    payments = _SqlListQueries(
        session_factory,
        resource="payments",
        label="Paiement",
        model=PaymentModel,
        fields=[
            _f("id", KIND_ID, id_ops, PaymentModel.id, sortable=True),
            _f("customer_id", KIND_ID, id_ops, PaymentModel.customer_id),
            _f("method", KIND_ENUM, _EQ_OPS, PaymentModel.method, choices=tuple(m.value for m in PaymentMethod)),
            _f("status", KIND_ENUM, _EQ_OPS, PaymentModel.status, choices=tuple(s.value for s in PaymentStatus)),
            _f("currency", KIND_ENUM, _EQ_OPS, PaymentModel.currency, choices=_CURRENCIES),
            _f("reference", KIND_STRING, _TEXT_OPS, PaymentModel.reference),
            _f("payment_date", KIND_DATE, _RANGE_OPS, PaymentModel.payment_date, sortable=True),
            _Field(FieldInfo("updated_at", KIND_DATETIME, _RANGE_OPS, True), PaymentModel.updated_at),
        ],
        default_sort=(("payment_date", True),),
        hydrate=_hydrate_payments,
    )
    return SalesQueries(customers=customers, payments=payments, invoices=invoices)
