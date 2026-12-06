"""Lecture paginee SQL (D3) : pagination par curseur (keyset), filtres types, tri sur colonnes autorisees.

Securite : les noms de colonnes viennent exclusivement des tables `_Field.column` declarees ici ; les
valeurs sont toujours des parametres liees. Rien de ce que fournit le client n'atteint le SQL en tant que
fragment. Les listes ne chargent que la page demandee (+1 element) et leurs lignes enfants en une requete.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any, Generic, TypeVar, cast

from sqlalchemy import ColumnElement, and_, or_, select
from sqlalchemy.orm import Session, sessionmaker

from vorpal.core import Currency, Money
from vorpal.modules.ventes.adapters.persistence.mappers import (
    customer_from_model,
    invoice_from_model,
    order_from_model,
    payment_from_model,
    quote_from_model,
)
from vorpal.modules.ventes.adapters.persistence.models import (
    CustomerModel,
    InvoiceLineModel,
    OrderLineModel,
    PaymentAllocationModel,
    PaymentModel,
    QuoteLineModel,
    QuoteModel,
    SalesInvoiceModel,
    SalesOrderModel,
)
from vorpal.modules.ventes.adapters.persistence.sync import meta_of
from vorpal.modules.ventes.domain.customers import Customer
from vorpal.modules.ventes.domain.errors import SalesValidationError
from vorpal.modules.ventes.domain.invoices import InvoiceStatus, SalesInvoice
from vorpal.modules.ventes.domain.orders import OrderStatus, SalesOrder
from vorpal.modules.ventes.domain.payments import Payment, PaymentMethod, PaymentStatus
from vorpal.modules.ventes.domain.quotes import Quote, QuoteStatus
from vorpal.modules.ventes.ports.queries import (
    FILTER_AS_OF,
    FILTER_OVERDUE,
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
    DocumentQueries,
    FieldInfo,
    FilterValue,
    KeyValue,
    ListedItem,
    ListQueries,
    ListResult,
    SalesQueries,
    UnpaidInvoice,
    UnpaidQueries,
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


def _hydrate_quotes(session: Session, rows: Sequence[Any]) -> list[Quote]:
    ids = [row.id for row in rows]
    by_quote: dict[str, list[QuoteLineModel]] = {i: [] for i in ids}
    if ids:
        stmt = select(QuoteLineModel).where(QuoteLineModel.quote_id.in_(ids))
        for line in session.scalars(stmt.order_by(QuoteLineModel.line_order.asc())).all():
            by_quote[line.quote_id].append(line)
    return [quote_from_model(row, by_quote[row.id]) for row in rows]


def _hydrate_orders(session: Session, rows: Sequence[Any]) -> list[SalesOrder]:
    ids = [row.id for row in rows]
    by_order: dict[str, list[OrderLineModel]] = {i: [] for i in ids}
    if ids:
        stmt = select(OrderLineModel).where(OrderLineModel.order_id.in_(ids))
        for line in session.scalars(stmt.order_by(OrderLineModel.line_order.asc())).all():
            by_order[line.order_id].append(line)
    return [order_from_model(row, by_order[row.id]) for row in rows]


def build_document_queries(session_factory: sessionmaker[Session]) -> DocumentQueries:
    """Lectures paginees des devis et des commandes (D5) : filtres et tri sur colonnes autorisees, en SQL."""
    quotes = _SqlListQueries(
        session_factory,
        resource="quotes",
        label="Devis",
        model=QuoteModel,
        fields=[
            _f("id", KIND_ID, _EQ_OPS, QuoteModel.id, sortable=True),
            _f("number", KIND_STRING, _TEXT_OPS, QuoteModel.number),
            _f("customer_id", KIND_ID, _EQ_OPS, QuoteModel.customer_id),
            _f("status", KIND_ENUM, _EQ_OPS, QuoteModel.status, choices=tuple(s.value for s in QuoteStatus)),
            _f("currency", KIND_ENUM, _EQ_OPS, QuoteModel.currency, choices=_CURRENCIES),
            _f("quote_date", KIND_DATE, _RANGE_OPS, QuoteModel.quote_date, sortable=True),
            _f("valid_until", KIND_DATE, _RANGE_OPS, QuoteModel.valid_until, sortable=True),
            _Field(FieldInfo("updated_at", KIND_DATETIME, _RANGE_OPS, True), QuoteModel.updated_at),
        ],
        default_sort=(("quote_date", True),),
        hydrate=_hydrate_quotes,
    )
    orders = _SqlListQueries(
        session_factory,
        resource="orders",
        label="Commande",
        model=SalesOrderModel,
        fields=[
            _f("id", KIND_ID, _EQ_OPS, SalesOrderModel.id, sortable=True),
            _f("number", KIND_STRING, _TEXT_OPS, SalesOrderModel.number),
            _f("customer_id", KIND_ID, _EQ_OPS, SalesOrderModel.customer_id),
            _f("status", KIND_ENUM, _EQ_OPS, SalesOrderModel.status, choices=tuple(s.value for s in OrderStatus)),
            _f("currency", KIND_ENUM, _EQ_OPS, SalesOrderModel.currency, choices=_CURRENCIES),
            _f("order_date", KIND_DATE, _RANGE_OPS, SalesOrderModel.order_date, sortable=True),
            _f("quote_id", KIND_ID, _EQ_OPS, SalesOrderModel.quote_id),
            _Field(FieldInfo("updated_at", KIND_DATETIME, _RANGE_OPS, True), SalesOrderModel.updated_at),
        ],
        default_sort=(("order_date", True),),
        hydrate=_hydrate_orders,
    )
    return DocumentQueries(quotes=quotes, orders=orders)


# ---------------------------------------------------------------------- impayes (D4)
#: Une facture n'est « impayee » que si elle est emise (cf. `InvoiceQueryService.list_overdue`).
_UNPAID_STATUSES = (InvoiceStatus.VALIDATED.value, InvoiceStatus.CERTIFIED.value)
#: Taille maximale d'un lot de parcours : la memoire reste bornee quel que soit le nombre de factures.
_SCAN_BATCH = 1000
_SCAN_FIRST_BATCH = 100


def _zero(currency: Currency) -> Money:
    return Money(Decimal("0.00"), currency)


def _credited(amounts: Sequence[Decimal], currency: Currency) -> Money:
    """Meme somme que `credited_total` : avoirs emis (statut filtre en SQL), dans l'ordre de lecture."""
    total = _zero(currency)
    for amount in amounts:
        total = total + Money(amount, currency)
    return total


class _SqlUnpaidQueries(_SqlListQueries[UnpaidInvoice]):
    """Impayes par curseur : prefiltrage SQL sur colonnes non monetaires, solde net sur les candidats.

    Les montants sont du texte (`DecimalText`) : aucune somme ni comparaison en SQL. Le parcours se fait
    donc par lots dans l'ordre du tri, le solde net est calcule sur les seules colonnes utiles (pas de
    lignes de facture), les avoirs d'un lot sont lus en une requete, et le parcours s'arrete des que
    `limit + 1` impayes sont trouves. Seule la page rendue est hydratee en entites completes.
    """

    def __init__(self, session_factory: sessionmaker[Session], today: Callable[[], date]) -> None:
        model = SalesInvoiceModel
        self._today = today
        super().__init__(
            session_factory,
            resource="unpaid_invoices",
            label="Facture",
            model=model,
            fields=[
                _f("id", KIND_ID, _EQ_OPS, model.id, sortable=True),
                _f("number", KIND_STRING, _TEXT_OPS, model.number),
                _f("customer_id", KIND_ID, _EQ_OPS, model.customer_id),
                _f("status", KIND_ENUM, _EQ_OPS, model.status, choices=_UNPAID_STATUSES),
                _f("currency", KIND_ENUM, _EQ_OPS, model.currency, choices=_CURRENCIES),
                _f("invoice_date", KIND_DATE, _RANGE_OPS, model.invoice_date, sortable=True),
                _f("due_date", KIND_DATE, _RANGE_OPS, model.due_date, sortable=True),
                _f(FILTER_AS_OF, KIND_DATE, frozenset({OP_EQ}), None),
                _f(FILTER_OVERDUE, KIND_BOOL, frozenset({OP_EQ}), None),
            ],
            default_sort=(("due_date", False),),
            hydrate=lambda session, rows: self._hydrate_rows(session, rows, self._today()),
        )

    # ------------------------------------------------------------------ calcul du solde net
    def _credit_amounts(self, session: Session, invoice_ids: Sequence[str]) -> dict[str, list[Decimal]]:
        """Avoirs emis par facture d'origine, pour tout un lot (une seule requete)."""
        model = SalesInvoiceModel
        stmt = select(model.original_invoice_id, model.total_ttc).where(
            model.original_invoice_id.in_(list(invoice_ids)),
            model.status.in_(_UNPAID_STATUSES),
            model.total_ttc.is_not(None),
        )
        found: dict[str, list[Decimal]] = {}
        rows: Sequence[Any] = session.execute(stmt).all()
        for original_id, total in rows:
            found.setdefault(original_id, []).append(total)
        return found

    def _net_due(self, session: Session, row: Any, credits: Mapping[str, Sequence[Decimal]]) -> Money:
        currency = Currency(row.currency)
        if row.total_ttc is None:  # donnee atypique pour une facture emise : on suit le domaine
            header = session.get(SalesInvoiceModel, row.id)
            lines = session.scalars(select(InvoiceLineModel).where(InvoiceLineModel.invoice_id == row.id)).all()
            assert header is not None
            total = invoice_from_model(header, list(lines)).effective_total_ttc
        else:
            total = Money(row.total_ttc, currency)
        paid = Money(row.paid_amount, currency) if row.paid_amount is not None else _zero(currency)
        return total - _credited(credits.get(row.id, ()), currency) - paid

    # ------------------------------------------------------------------ hydratation de la page
    def _hydrate_rows(self, session: Session, rows: Sequence[Any], as_of: date) -> list[UnpaidInvoice]:
        invoices = _hydrate_invoices(session, rows)
        credits = self._credit_amounts(session, [row.id for row in rows])
        customer_ids = {row.customer_id for row in rows}
        names: dict[str, str] = {}
        if customer_ids:
            stmt = select(CustomerModel.id, CustomerModel.name).where(CustomerModel.id.in_(customer_ids))
            pairs: Sequence[Any] = session.execute(stmt).all()
            names = {cid: name for cid, name in pairs}
        result: list[UnpaidInvoice] = []
        for row, invoice in zip(rows, invoices, strict=True):
            credited = _credited(credits.get(row.id, ()), invoice.currency)
            paid = invoice.effective_paid_amount
            result.append(
                UnpaidInvoice(
                    invoice=invoice,
                    customer_name=names.get(row.customer_id, row.customer_id),
                    credited=credited,
                    paid=paid,
                    net_due=invoice.effective_total_ttc - credited - paid,
                    days_overdue=(as_of - invoice.due_date).days if as_of > invoice.due_date else 0,
                )
            )
        return result

    # ------------------------------------------------------------------ parcours borne
    def _computed_filters(self, filters: Sequence[tuple[str, str, FilterValue]]) -> tuple[date, bool, list[tuple[str, str, FilterValue]]]:
        """Separe `as_of` / `overdue` (calcules) des filtres sur colonnes ; chacun une seule fois."""
        as_of = self._today()
        overdue = False
        seen: set[str] = set()
        columns: list[tuple[str, str, FilterValue]] = []
        for name, op, value in filters:
            if name not in (FILTER_AS_OF, FILTER_OVERDUE):
                columns.append((name, op, value))
                continue
            info = self._fields[name].info
            if op != OP_EQ or name in seen:
                raise SalesValidationError(f"Filtre invalide sur '{name}'.")
            seen.add(name)
            _check_value(info, value)
            if name == FILTER_AS_OF:
                as_of = cast("date", value)
            else:
                overdue = cast("bool", value)
        return as_of, overdue, columns

    def _scan(
        self,
        session: Session,
        terms: Sequence[tuple[str, bool]],
        conditions: Sequence[ColumnElement[bool]],
        after: Sequence[object] | None,
        wanted: int,
    ) -> Sequence[Any]:
        """Lignes legeres (sans lignes de facture) des `wanted` premiers impayes apres `after`."""
        model = SalesInvoiceModel
        columns = (
            model.id, model.currency, model.total_ttc, model.paid_amount, model.invoice_date, model.due_date,
        )
        order = [self._fields[n].column.desc() if d else self._fields[n].column.asc() for n, d in terms]
        found: list[Any] = []
        cursor = after
        batch = min(_SCAN_BATCH, max(_SCAN_FIRST_BATCH, 2 * wanted))
        while True:
            where = list(conditions)
            if cursor is not None:
                where.append(self._keyset(list(terms), cursor))
            stmt = select(*columns).where(*where).order_by(*order).limit(batch)
            rows: Sequence[Any] = session.execute(stmt).all()
            credits = self._credit_amounts(session, [row.id for row in rows]) if rows else {}
            for row in rows:
                if self._net_due(session, row, credits).amount > 0:
                    found.append(row)
                    if len(found) >= wanted:
                        return found
            if len(rows) < batch:
                return found
            last = rows[-1]
            cursor = tuple(_key_value(self._fields[n].info, getattr(last, self._fields[n].column.key)) for n, _ in terms)
            batch = min(_SCAN_BATCH, batch * 2)

    # ------------------------------------------------------------------ lecture
    def list(
        self,
        *,
        limit: int,
        sort: Sequence[tuple[str, bool]] = (),
        filters: Sequence[tuple[str, str, FilterValue]] = (),
        after: Sequence[KeyValue] | None = None,
        include_deleted: bool = False,
    ) -> ListResult[UnpaidInvoice]:
        if not 1 <= limit <= MAX_LIMIT:
            raise SalesValidationError(f"La limite doit etre comprise entre 1 et {MAX_LIMIT}.")
        terms = self._normalise_sort(sort)
        as_of, overdue, column_filters = self._computed_filters(filters)
        model = SalesInvoiceModel
        conditions: list[ColumnElement[bool]] = [self._condition(n, o, v) for n, o, v in column_filters]
        conditions += [model.invoice_type == "vente", model.status.in_(_UNPAID_STATUSES)]
        # Prefiltre sans risque : meme texte TTC et encaisse => solde net = -avoirs <= 0 (jamais impaye).
        conditions.append(_cond(or_(model.total_ttc.is_(None), model.paid_amount.is_(None), model.paid_amount != model.total_ttc)))
        if not include_deleted:
            conditions.append(model.deleted_at.is_(None))
        if overdue:
            conditions.append(model.due_date < as_of)
        with self._factory() as session:
            found = self._scan(session, terms, conditions, after, limit + 1)
            page = found[:limit]
            models: dict[str, Any] = {}
            if page:
                stmt = select(model).where(model.id.in_([row.id for row in page]))
                models = {m.id: m for m in session.scalars(stmt).all()}
            ordered = [models[row.id] for row in page]
            entities = self._hydrate_rows(session, ordered, as_of)
            items = tuple(
                ListedItem(
                    versioned=Versioned(entity=entity, meta=meta_of(header)),
                    key=tuple(_key_value(self._fields[n].info, getattr(row, self._fields[n].column.key)) for n, _ in terms),
                )
                for row, header, entity in zip(page, ordered, entities, strict=True)
            )
        return ListResult(items=items, has_more=len(found) > limit)

    def get_versioned(self, entity_id: str) -> Versioned[UnpaidInvoice] | None:
        """L'impaye d'une facture a la date du jour ; `None` si absente, supprimee ou non impayee."""
        page = self.list(limit=1, filters=[("id", OP_EQ, entity_id)])
        return page.items[0].versioned if page.items else None


def build_unpaid_queries(session_factory: sessionmaker[Session], today: Callable[[], date]) -> UnpaidQueries:
    """Construit la lecture paginee des impayes (D4). `today` fournit la date de reference par defaut."""
    return _SqlUnpaidQueries(session_factory, today)
