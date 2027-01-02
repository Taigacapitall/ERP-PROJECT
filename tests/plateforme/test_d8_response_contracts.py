"""Brique D8, lot A : contrats de réponse de l'OpenAPI complète.

Ce que ces tests prouvent :

1. **Fidélité** : pour CHAQUE opération de l'API, une vraie requête (vrais services, vraie base, vraies
   sessions) rend un corps que le modèle déclaré accepte en mode strict, et le parcours couvre toutes les
   opérations de l'OpenAPI (sinon une opération pourrait échapper au contrôle).
2. **Garde** : aucune opération à corps JSON n'est publiée sans schéma précis (liste d'exceptions explicite).
3. **Correspondance** : chaque ``Literal`` de la Plateforme égale l'énumération du domaine (le domaine ne
   s'importe que d'ici, jamais de ``vorpal/plateforme``, règle R1).
4. **Dérive** : un champ de plus, de moins ou d'un autre type casse la validation.
5. **Erreurs** : chaque code que D5/D6/D7 documentent est déclaré sur l'opération concernée.
6. **Comportement inchangé** : aucune de ces routes n'utilise ``response_model`` (FastAPI ne
   re-sérialise ni ne filtre rien) ; la comparaison avant/après des corps est dans le rapport D8-A.
"""

from __future__ import annotations

import copy
import importlib.util
import json
import re
import typing
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.routing import APIRoute
from pydantic import BaseModel, ValidationError

from tests.plateforme import api_world as aw
from tests.plateforme.api_world import World
from tests.plateforme.d6_world import D6, OWNER_A, d6  # noqa: F401  (fixture)
from tests.plateforme.d8_flow import Exchange, full_app, prepare_world, run_full_flow
from vorpal.core import Currency, Money
from vorpal.core.partners import Partner, PartnerType
from vorpal.modules.ventes.domain.customers import ContactPerson, Customer, PaymentTerms
from vorpal.modules.ventes.domain.invoices import (
    FiscalStamp,
    InvoiceLine,
    InvoiceStatus,
    SalesInvoice,
)
from vorpal.modules.ventes.domain.orders import OrderLine, OrderStatus, SalesOrder
from vorpal.modules.ventes.domain.payments import (
    Allocation,
    Payment,
    PaymentMethod,
    PaymentStatus,
)
from vorpal.modules.ventes.domain.quotes import Quote, QuoteLine, QuoteStatus
from vorpal.modules.ventes.ports.queries import UnpaidInvoice
from vorpal.modules.ventes.services.invoice_queries import (
    CurrencyTotals,
    CustomerStatement,
    InvoiceView,
)
from vorpal.plateforme.api import health, schemas
from vorpal.plateforme.api.encoding import jsonable
from vorpal.plateforme.api.errors import Problem
from vorpal.plateforme.api.guards import REGISTRY_ATTR
from vorpal.plateforme.api.schemas import (
    base,
    changes,
    company,
    customers,
    invoices,
    members,
    orders,
    payments,
    quotes,
)
from vorpal.plateforme.audit.changes import OP_DELETE, OP_UPSERT, load_entities

box = aw.box
strategy = aw.strategy
world = aw.world

ROOT = Path(__file__).resolve().parents[2]
Operation = tuple[str, str]  # (méthode, chemin OpenAPI)

#: Opérations sans corps JSON à typer : exceptions EXPLICITES de la garde.
NO_CONTENT: frozenset[Operation] = frozenset(
    {
    ("DELETE", "/api/v1/treasury/statements/{batch_id}"),
        ("POST", "/api/v1/auth/logout"),
        ("POST", "/api/v1/auth/password"),
        ("DELETE", "/api/v1/invoices/{invoice_id}"),
    }
)
#: Déjà typées avant D8 (auth, navigation, sondes) : leurs modèles ne sont pas en ``extra="forbid"`` et
#: D8 ne les modifie pas ; elles restent des références précises (``$ref``).
TYPED_BEFORE_D8: frozenset[Operation] = frozenset(
    {
        ("POST", "/api/v1/auth/company"),
        ("POST", "/api/v1/auth/login"),
        ("GET", "/api/v1/auth/me"),
        ("GET", "/api/v1/navigation"),
        ("GET", "/healthz"),
        ("GET", "/readyz"),
    }
)
#: Fichiers téléchargeables : type de contenu déclaré, pas de schéma JSON.
FILES: dict[Operation, str] = {
    ("GET", "/api/v1/treasury/movements.xlsx"): "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ("GET", "/api/v1/treasury/movements/{movement_id}/attachment"): "application/octet-stream",
    ("GET", "/api/v1/imports/batches/{batch_id}/report.csv"): "text/csv",
    ("GET", "/api/v1/accounting/exports/trial-balance.xlsx"): "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ("GET", "/api/v1/accounting/exports/general-ledger.xlsx"): "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ("GET", "/api/v1/accounting/exports/balance-sheet.xlsx"): "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ("GET", "/api/v1/accounting/exports/income-statement.xlsx"): "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ("GET", "/api/v1/accounting/exports/journal.xlsx"): "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ("GET", "/api/v1/quotes/{quote_id}/pdf"): "application/pdf",
    ("GET", "/api/v1/invoices/{invoice_id}/pdf"): "application/pdf",
    ("GET", "/api/v1/invoices/export.csv"): "text/csv",
    ("GET", "/api/v1/imports/batches/{batch_id}/results.csv"): "text/csv",
    ("GET", "/api/v1/invoices/export.xlsx"): "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ("GET", "/api/v1/imports/templates/{template_id}"): (
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    ),
}


# ---------------------------------------------------------------------------------------- outils
@dataclass(frozen=True)
class RouteRef:
    """Une route et son chemin COMPLET (préfixe du routeur compris)."""

    route: APIRoute
    path: str

    def matches(self, method: str, path: str) -> bool:
        pattern = re.sub(r"\{[^/}]+\}", "[^/]+", re.escape(self.path).replace("\\{", "{").replace("\\}", "}"))
        return method in self.route.methods and re.fullmatch(pattern, path) is not None


def _routes(app: FastAPI) -> list[RouteRef]:
    """Routes réelles, dans l'ordre d'enregistrement (depuis FastAPI 0.16x ``app.routes`` est opaque)."""
    registry: list[tuple[Any, str]] = [(health.router, ""), *getattr(app.state, REGISTRY_ATTR)]
    return [
        RouteRef(route, prefix + route.path)
        for router, prefix in registry
        for route in router.routes
        if isinstance(route, APIRoute)
    ]


def _route_of(app: FastAPI, method: str, path: str) -> RouteRef | None:
    """La route que Starlette choisirait : la première, dans l'ordre d'enregistrement."""
    return next((r for r in _routes(app) if r.matches(method, path)), None)


def _success_model(route: APIRoute, status: int) -> type[BaseModel] | None:
    declared = route.responses.get(status)
    if declared is not None and "model" in declared:
        model = declared["model"]
        assert isinstance(model, type) and issubclass(model, BaseModel)
        return model
    if status == (route.status_code or 200) and isinstance(route.response_model, type):
        return route.response_model if issubclass(route.response_model, BaseModel) else None
    return None


def _declared(app: FastAPI, ref: RouteRef, status: int) -> dict[str, Any] | None:
    """L'entrée de l'OpenAPI GÉNÉRÉE pour ce code (communs du routeur compris)."""
    for method in ref.route.methods:
        entry: dict[str, Any] | None = app.openapi()["paths"][ref.path][method.lower()]["responses"].get(
            str(status)
        )
        if entry is not None:
            return entry
    return None


def check_exchange(app: FastAPI, ex: Exchange) -> list[str]:
    """Écarts entre une réponse réelle et le contrat déclaré (liste vide = conforme)."""
    label = f"{ex.method} {ex.path} -> {ex.response.status_code}"
    ref = _route_of(app, ex.method, ex.path)
    if ref is None:
        return [f"{label} : aucune route"]
    response, status = ex.response, ex.response.status_code
    declared = _declared(app, ref, status)
    ctype = response.headers.get("content-type", "").split(";")[0].strip()
    problems: list[str] = []
    if status >= 400:
        if declared is None or "application/problem+json" not in declared.get("content", {}):
            return [f"{label} : code d'erreur non déclaré sur cette opération"]
        try:
            Problem.model_validate_json(response.content, strict=True)
        except ValidationError as exc:
            problems.append(f"{label} : corps d'erreur non conforme : {exc.errors()[:3]}")
        return problems
    if status == 204:
        return [f"{label} : un 204 a un corps"] if response.content else []
    assert declared is not None, label
    model = _success_model(ref.route, status)
    if ctype == "application/json":
        if model is None:
            return [f"{label} : corps JSON sans modèle déclaré"]
        try:
            model.model_validate_json(response.content, strict=True)
        except ValidationError as exc:
            problems.append(f"{label} : {model.__name__} refuse le corps réel : {exc.errors()[:3]}")
    elif ctype not in declared.get("content", {}):
        problems.append(f"{label} : type de contenu {ctype!r} non déclaré ({sorted(declared.get('content', {}))})")
    declared_headers = {k.lower() for k in declared.get("headers", {})}
    for header in ("etag", "location"):
        if header in response.headers and header not in declared_headers:
            problems.append(f"{label} : en-tête {header.upper()} posé mais non déclaré")
    return problems


def full_openapi() -> dict[str, Any]:
    """L'OpenAPI complète, produite par le script même qui écrit ``web/openapi/openapi.full.json``."""
    path = ROOT / "web" / "tools" / "export_openapi_front.py"
    spec = importlib.util.spec_from_file_location("export_openapi_front", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    schema = json.loads(module.render())
    assert isinstance(schema, dict)
    return schema


def operations(schema: dict[str, Any]) -> Iterator[tuple[Operation, dict[str, Any]]]:
    for path, item in schema["paths"].items():
        for method, operation in item.items():
            yield (method.upper(), path), operation


# ------------------------------------------------------------------- 1. fidélité (vraies requêtes)
def test_every_operation_returns_what_its_model_declares(world: World, d6: D6) -> None:  # noqa: F811
    prepare_world(world)
    app = full_app(world)
    flow = run_full_flow(app, world, owner_email=OWNER_A, roles=d6.roles_a)

    problems = [p for ex in flow for p in check_exchange(app, ex)]
    assert not problems, "\n".join(problems)

    # Couverture : une vraie requête par opération de l'OpenAPI (sinon rien ne la contrôle).
    called: set[Operation] = set()
    for ex in flow:
        ref = _route_of(app, ex.method, ex.path)
        assert ref is not None
        called.add((ex.method, ref.path))
    real = {r.path for r in _routes(app) if r.route.endpoint.__module__.startswith("vorpal.plateforme.api")}
    published = {op for op, _ in operations(app.openapi()) if op[1] in real}  # sans les routes d'essai du monde
    assert published - called == set(), f"opérations jamais appelées : {sorted(published - called)}"
    assert len(published) >= 57


# ----------------------------------------------------------------------- 2. garde « aucun schéma »
def test_no_json_operation_is_published_without_a_precise_schema() -> None:
    schema = full_openapi()
    components = schema["components"]["schemas"]
    loose: list[str] = []
    seen: set[Operation] = set()
    for op, operation in operations(schema):
        seen.add(op)
        for status, response in operation["responses"].items():
            if not status.startswith("2"):
                continue
            content = response.get("content", {})
            if op in FILES:
                assert FILES[op] in content, f"{op} : {FILES[op]} non déclaré"
                assert "application/json" not in content, f"{op} : corps JSON générique résiduel"
                continue
            if op in NO_CONTENT:
                assert not content, f"{op} : un 204 ne décrit aucun corps"
                continue
            body = content.get("application/json", {}).get("schema")
            if body is None or set(body) != {"$ref"}:
                loose.append(f"{op} {status} : {body}")
                continue
            target = components[body["$ref"].rsplit("/", 1)[-1]]
            if target.get("additionalProperties") is not False and op not in TYPED_BEFORE_D8:
                loose.append(f"{op} {status} : {body['$ref']} n'est pas strict")
    assert not loose, "\n".join(loose)
    # Les listes d'exceptions ne contiennent que des opérations qui existent (pas d'entrée périmée).
    assert (set(FILES) | NO_CONTENT | TYPED_BEFORE_D8) <= seen


def test_declared_routes_never_use_response_model(world: World) -> None:
    """Décision D8-2 : ``responses=`` documentaire. Un ``response_model`` validerait et filtrerait."""
    app = full_app(world)
    offenders = [
        f"{sorted(r.route.methods)} {r.path}"
        for r in _routes(app)
        if r.route.endpoint.__module__.startswith("vorpal.plateforme.api")
        and (r.route.methods and (sorted(r.route.methods)[0], r.path) not in TYPED_BEFORE_D8)
        and r.route.response_field is not None
    ]
    assert not offenders, offenders


# ------------------------------------------------------------------ 3. Literal == énumération du domaine
def _values(enum: Any) -> set[str]:
    return {member.value for member in enum}


def _literal(alias: Any) -> set[str]:
    return set(typing.get_args(alias))


def test_every_literal_equals_its_domain_enumeration() -> None:
    expected: dict[str, tuple[Any, set[str]]] = {
        "CurrencyCode": (base.CurrencyCode, _values(Currency)),
        "PartnerKind": (customers.PartnerKind, set(typing.get_args(PartnerType))),
        "QuoteStatusCode": (quotes.QuoteStatusCode, _values(QuoteStatus)),
        "OrderStatusCode": (orders.OrderStatusCode, _values(OrderStatus)),
        "PaymentMethodCode": (payments.PaymentMethodCode, _values(PaymentMethod)),
        "PaymentStatusCode": (payments.PaymentStatusCode, _values(PaymentStatus)),
        "InvoiceStatusCode": (invoices.InvoiceStatusCode, _values(InvoiceStatus)),
        "InvoiceTypeCode": (
            invoices.InvoiceTypeCode,
            set(typing.get_args(typing.get_type_hints(SalesInvoice)["invoice_type"])),
        ),
        "ChangeEntityType": (changes.ChangeEntityType, {e.entity_type for e in load_entities()}),
        "ChangeOp": (changes.ChangeOp, {OP_UPSERT, OP_DELETE}),
    }
    for name, (alias, domain) in expected.items():
        assert _literal(alias) == domain, f"{name} : {_literal(alias)} != {domain}"


# ----------------------------------------------------------------- 4. dérive : un écart casse la validation
NOW = datetime(2026, 12, 18, 9, 30, tzinfo=UTC)


def _money(amount: str, currency: Currency = Currency.USD) -> Money:
    return Money(Decimal(amount), currency)


def _invoice(*, stamped: bool) -> SalesInvoice:
    line = InvoiceLine(
        item_code="ART-1",
        designation="Prestation",
        quantity=Decimal("2"),
        unit_price_ht=_money("50.00"),
        discount_percent=Decimal("5"),
        order_line_id="L1",
    )
    stamp = (
        FiscalStamp("DEV-1", "AUTH-9", "QR==", NOW, {"counter": 12, "label": "A", "ratio": Decimal("0.50")})
        if stamped
        else None
    )
    return SalesInvoice(
        id="I1",
        customer_id="C1",
        invoice_date=date(2026, 12, 1),
        due_date=date(2026, 12, 31),
        currency=Currency.USD,
        lines=(line,),
        number="FAC-2026-000001",
        status=InvoiceStatus.CERTIFIED if stamped else InvoiceStatus.DRAFT,
        order_id="O1",
        total_ht=_money("95.00"),
        total_vat=_money("15.20"),
        total_ttc=_money("110.20"),
        paid_amount=_money("0.00"),
        fiscal_stamp=stamp,
    )


def _payment() -> Payment:
    allocation = Allocation("A1", "P1", "I1", _money("30.00"), date(2026, 12, 2))
    return Payment(
        "P1", "C1", _money("50.00"), date(2026, 12, 2), PaymentMethod.MOBILE_MONEY,
        reference="REF-1", order_id="O1", allocations=(allocation,),
    )


def _view(invoice: SalesInvoice) -> InvoiceView:
    zero = _money("0.00")
    return InvoiceView(invoice, "Alpha", zero, zero, _money("110.20"), 3, "Certifiée", False)


@dataclass(frozen=True)
class Sample:
    model: type[BaseModel]
    payload: dict[str, Any]


def _samples() -> list[Sample]:
    customer = Customer(
        partner=Partner("C1", "Alpha", "client", nif="A1", rccm="R1", address="Kinshasa"),
        contacts=(ContactPerson("Awa", "awa@exemple.cd", "+243", "DAF"),),
        payment_terms=PaymentTerms(15, "Net 15"),
        preferred_currency=Currency.CDF,
    )
    quote = Quote(
        "Q1", "DEV-1", "C1", date(2026, 12, 1), date(2027, 1, 31), Currency.USD,
        (QuoteLine("ART-1", "Prestation", Decimal("2"), _money("50.00")),),
        status=QuoteStatus.CONVERTED, converted_order_id="O1",
    )
    order = SalesOrder(
        "O1", "CMD-1", "C1", date(2026, 12, 1), Currency.USD,
        (OrderLine("L1", "ART-1", "Prestation", Decimal("2"), _money("50.00")),),
        status=OrderStatus.CONFIRMED, quote_id="Q1", deposit_required=_money("10.00"),
    )
    stamped, draft = _invoice(stamped=True), _invoice(stamped=False)
    unpaid = UnpaidInvoice(stamped, "Alpha", _money("0.00"), _money("0.00"), _money("110.20"), 3)
    statement = CustomerStatement(
        "C1", "Alpha", (_view(stamped),), (_payment(),),
        {Currency.USD: CurrencyTotals(_money("110.20"), _money("0.00"), _money("50.00"), _money("60.20"))},
    )
    statement_json = jsonable(statement)
    statement_json["totals"] = {c.value: jsonable(t) for c, t in statement.totals.items()}
    return [
        Sample(customers.CustomerOut, jsonable(customer)),
        Sample(quotes.QuoteOut, jsonable(quote)),
        Sample(orders.OrderOut, jsonable(order)),
        Sample(invoices.InvoiceOut, jsonable(stamped)),
        Sample(invoices.InvoiceOut, jsonable(draft)),
        Sample(invoices.InvoiceViewOut, jsonable(_view(stamped))),
        Sample(invoices.UnpaidInvoiceOut, {"id": unpaid.id, **jsonable(unpaid)}),
        Sample(invoices.CustomerStatementOut, statement_json),
        Sample(payments.PaymentOut, jsonable(_payment())),
    ]


SAMPLES = _samples()
IDS = [f"{s.model.__name__}-{i}" for i, s in enumerate(SAMPLES)]


@pytest.mark.parametrize("sample", SAMPLES, ids=IDS)
def test_a_real_domain_payload_is_accepted_in_strict_mode(sample: Sample) -> None:
    sample.model.model_validate_json(json.dumps(sample.payload), strict=True)


def _walk(value: Any, path: tuple[Any, ...] = ()) -> Iterator[tuple[tuple[Any, ...], Any]]:
    yield path, value
    if isinstance(value, dict):
        for key, child in value.items():
            yield from _walk(child, (*path, key))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from _walk(child, (*path, index))


def _at(root: Any, path: tuple[Any, ...]) -> Any:
    for step in path:
        root = root[step]
    return root


@pytest.mark.parametrize("sample", SAMPLES, ids=IDS)
def test_any_drift_in_the_payload_is_refused(sample: Sample) -> None:
    """À chaque niveau : un champ en plus, un champ en moins, un type changé => refus."""
    refused = 0
    for path, node in _walk(sample.payload):
        if not isinstance(node, dict):
            continue
        if not (path and path[-1] == "counters"):  # contenu libre du cachet DGI
            extra = copy.deepcopy(sample.payload)
            _at(extra, path)["champ_inattendu"] = "x"
            with pytest.raises(ValidationError):
                sample.model.model_validate_json(json.dumps(extra), strict=True)
            refused += 1
        for key in node:
            if path and path[-1] == "counters":
                continue  # contenu libre du cachet DGI : pas de champ obligatoire
            if sample.model is invoices.CustomerStatementOut and path == ("totals",):
                continue  # clés = devises présentes : un total de moins n'est pas une dérive
            missing = copy.deepcopy(sample.payload)
            del _at(missing, path)[key]
            with pytest.raises(ValidationError):
                sample.model.model_validate_json(json.dumps(missing), strict=True)
            refused += 1
    for path, node in _walk(sample.payload):
        if isinstance(node, str | bool | int) and path:
            retyped = copy.deepcopy(sample.payload)
            parent = _at(retyped, path[:-1])
            parent[path[-1]] = {"x": 1}  # un objet là où le contrat dit autre chose
            with pytest.raises(ValidationError):
                sample.model.model_validate_json(json.dumps(retyped), strict=True)
            refused += 1
    assert refused > 10


@pytest.mark.parametrize(
    ("alias", "good", "bad"),
    [
        (base.DecimalStr, ["0", "12", "1240.00", "-3.5", "0.00000001", "12345678901234567890.12"], ["1e5", "1,5", "", "12.", ".5", "+3"]),
        (base.IsoDate, ["2026-12-18"], ["18/12/2026", "2026-12-18T00:00:00Z", "2026-1-1"]),
        (
            base.IsoDateTimeUtc,
            ["2026-12-18T09:30:00Z", "2026-12-18T09:30:00.123456Z"],
            ["2026-12-18T09:30:00+01:00", "2026-12-18 09:30:00Z", "2026-12-18"],
        ),
        (base.EtagStr, ['"v1"', '"v42"'], ["v1", 'W/"v1"', '"1"']),
    ],
)
def test_scalar_types_accept_the_wire_format_and_nothing_else(alias: Any, good: list[str], bad: list[str]) -> None:
    from pydantic import TypeAdapter

    adapter = TypeAdapter(alias)
    for value in good:
        adapter.validate_python(value, strict=True)
    for value in bad:
        with pytest.raises(ValidationError):
            adapter.validate_python(value, strict=True)


def test_every_amount_written_by_jsonable_matches_the_decimal_pattern() -> None:
    from pydantic import TypeAdapter

    adapter = TypeAdapter(base.DecimalStr)
    for raw in ("0", "1240.00", "-0.5", "1E+2", "0.0000001", "12345678901234567890.12", "1E-9"):
        adapter.validate_python(jsonable(Decimal(raw)), strict=True)


# ------------------------------------------------------------------------- 5. erreurs déclarées
_CUSTOMER_IF_MATCH = {
    ("PATCH", "/api/v1/customers/{customer_id}"),
    ("POST", "/api/v1/customers/{customer_id}/deactivate"),
    ("POST", "/api/v1/customers/{customer_id}/reactivate"),
    ("POST", "/api/v1/payments/{payment_id}/allocations"),
    ("POST", "/api/v1/payments/{payment_id}/cancel"),
    ("PUT", "/api/v1/users/{user_id}/role"),
    ("POST", "/api/v1/users/{user_id}/deactivate"),
    ("POST", "/api/v1/users/{user_id}/reactivate"),
    ("PATCH", "/api/v1/company"),
}
#: D5 : « Supprimer un brouillon de facture : If-Match optionnel » ; D6 : « reset-password : If-Match facultatif ».
_IF_MATCH_OPTIONAL = {
    ("DELETE", "/api/v1/invoices/{invoice_id}"),
    ("POST", "/api/v1/users/{user_id}/reset-password"),
}
#: D5 : « If-Match refusé » (400 ``if_match_unsupported``) sur devis, commandes, émission, avoir, annulation.
_IF_MATCH_REFUSED = {
    ("POST", "/api/v1/quotes"),
    ("POST", "/api/v1/quotes/{quote_id}/send"),
    ("POST", "/api/v1/quotes/{quote_id}/accept"),
    ("POST", "/api/v1/quotes/{quote_id}/reject"),
    ("POST", "/api/v1/quotes/{quote_id}/order"),
    ("POST", "/api/v1/orders"),
    ("PUT", "/api/v1/orders/{order_id}/lines"),
    ("PUT", "/api/v1/orders/{order_id}/deposit"),
    ("POST", "/api/v1/orders/{order_id}/confirm"),
    ("POST", "/api/v1/orders/{order_id}/cancel"),
    ("POST", "/api/v1/orders/{order_id}/invoice"),
    ("POST", "/api/v1/invoices/{invoice_id}/issue"),
    ("POST", "/api/v1/invoices/{invoice_id}/cancel"),
    ("POST", "/api/v1/invoices/{invoice_id}/credit-notes"),
}
_LISTS = {
    ("GET", "/api/v1/customers"),
    ("GET", "/api/v1/quotes"),
    ("GET", "/api/v1/orders"),
    ("GET", "/api/v1/invoices"),
    ("GET", "/api/v1/payments"),
    ("GET", "/api/v1/unpaid-invoices"),
    ("GET", "/api/v1/users"),
    ("GET", "/api/v1/changes"),
}
#: D5 « 409 conflit métier ou duplicate_id » et ``idempotency_in_progress`` ; D6 : ``user_exists``, ``last_owner``…
_CONFLICTS = (
    {op for op in _IF_MATCH_REFUSED}
    | {
        ("POST", "/api/v1/customers"),
        ("POST", "/api/v1/invoices"),
        ("POST", "/api/v1/payments"),
        ("POST", "/api/v1/payments/{payment_id}/allocations"),
        ("POST", "/api/v1/payments/{payment_id}/cancel"),
        ("POST", "/api/v1/users"),
        ("PUT", "/api/v1/users/{user_id}/role"),
        ("POST", "/api/v1/users/{user_id}/deactivate"),
        ("POST", "/api/v1/users/{user_id}/reactivate"),
        ("POST", "/api/v1/users/{user_id}/reset-password"),
        ("GET", "/api/v1/invoices/{invoice_id}/pdf"),  # D5 : un brouillon -> 409
    }
)


def _declared_statuses() -> dict[Operation, set[int]]:
    result: dict[Operation, set[int]] = {}
    for op, operation in operations(full_openapi()):
        result[op] = {int(s) for s in operation["responses"] if s.isdigit()}
    return result


def test_documented_error_codes_are_declared_on_their_operations() -> None:
    declared = _declared_statuses()
    expected: dict[Operation, set[int]] = {}

    def need(ops: set[Operation], *codes: int) -> None:
        for op in ops:
            expected.setdefault(op, set()).update(codes)

    need(_CUSTOMER_IF_MATCH, 400, 412, 428)
    need(_IF_MATCH_OPTIONAL, 400, 412)
    need(_IF_MATCH_REFUSED, 400)
    need(_LISTS, 400)
    need(_CONFLICTS, 409)
    expected.setdefault(("GET", "/api/v1/changes"), set()).add(410)
    for op, codes in sorted(expected.items()):
        assert op in declared, f"{op} : opération inconnue de l'OpenAPI"
        assert codes <= declared[op], f"{op} : manque {sorted(codes - declared[op])}"
    # Pas de promesse en trop : 428 seulement là où If-Match est obligatoire.
    wrong = {op for op, codes in declared.items() if 428 in codes and op not in _CUSTOMER_IF_MATCH}
    assert not wrong, f"428 déclaré sans If-Match obligatoire : {sorted(wrong)}"
    wrong = {op for op, codes in declared.items() if 412 in codes} - _CUSTOMER_IF_MATCH - _IF_MATCH_OPTIONAL
    assert not wrong, f"412 déclaré sans If-Match : {sorted(wrong)}"


# ----------------------------------------------------------------- la forme des modules de schémas
def test_every_response_model_is_strict() -> None:
    """Aucun modèle de réponse n'accepte un champ inconnu (``extra="forbid"``)."""
    checked = 0
    for module in (base, customers, quotes, orders, payments, invoices, members, company, changes):
        for value in vars(module).values():
            if isinstance(value, type) and issubclass(value, base.ResponseModel) and value.__module__ == module.__name__:
                assert value.model_config.get("extra") == "forbid", value.__name__
                checked += 1
    assert checked >= 30
    assert schemas.__doc__ is not None


def test_component_names_are_short_and_unambiguous() -> None:
    """Un nom de composant long (``module__Classe``, ``-Output``) signalerait deux modèles homonymes."""
    names = full_openapi()["components"]["schemas"]
    ugly = [n for n in names if "__" in n or n.endswith(("-Output", "-Input")) or "_" in n.strip("_")]
    assert not ugly, ugly
