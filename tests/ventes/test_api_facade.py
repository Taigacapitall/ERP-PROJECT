"""D5 / Facade `SalesApi` : validation de forme (pure) et appels reels sur SQLite / PostgreSQL."""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from typing import Any

import pytest

from tests.ventes.d3_world import World
from vorpal.core import Currency
from vorpal.modules.ventes.api_facade import (
    MAX_LINES,
    RESOURCES,
    SalesApi,
    parse_currency,
    parse_decimal,
    parse_method,
    parse_percent,
    parse_status,
)
from vorpal.modules.ventes.domain.errors import (
    SalesNotFoundError,
    SalesValidationError,
)
from vorpal.modules.ventes.domain.payments import PaymentMethod


# ------------------------------------------------------------------ analyse de forme (pure)
@pytest.mark.parametrize("raw", ["0", "1", "12.5", "0.000001", "999999999999999999", "100.00"])
def test_parse_decimal_accepts_plain_positive_decimal_strings(raw: str) -> None:
    assert parse_decimal(raw, "x") == Decimal(raw)


@pytest.mark.parametrize(
    "raw",
    ["", " 1", "1 ", "-1", "+1", "1e3", "1E3", "NaN", "Infinity", "1,5", "0x10", "1.", ".5", "1.1234567", "١٢", 5, 1.5, None, True],
)
def test_parse_decimal_refuses_anything_else(raw: Any) -> None:
    with pytest.raises(SalesValidationError):
        parse_decimal(raw, "x")


def test_parse_percent_is_bounded_to_100() -> None:
    assert parse_percent("100", "p") == Decimal("100")
    with pytest.raises(SalesValidationError):
        parse_percent("100.01", "p")


def test_parse_currency_method_status() -> None:
    assert parse_currency("USD") is Currency.USD
    assert parse_method("CASH") is PaymentMethod.CASH
    assert parse_status(None) is None
    for call, value in ((parse_currency, "EUR?"), (parse_method, "TROC"), (parse_status, "???")):
        with pytest.raises(SalesValidationError):
            call(value)


# ------------------------------------------------------------------ appels reels
def api(world: World) -> SalesApi:
    assert world.ventes.api is not None
    return world.ventes.api


def test_every_resource_has_a_paginated_port(world: World) -> None:
    for name in RESOURCES:
        port = api(world).list_port(name)
        assert port.resource and port.fields()
    with pytest.raises(SalesNotFoundError):
        api(world).list_port("inconnue")


def test_create_customer_returns_real_version_metadata(world: World) -> None:
    customer, meta = api(world).create_customer(
        world.actor, customer_id=str(uuid.uuid4()), name="Alpha", nif=None, rccm=None, address=None,
        contacts=[{"name": "Awa", "email": "awa@exemple.cd"}], payment_terms_days=15,
        payment_terms_label=None, preferred_currency="CDF",
    )
    assert meta.version == 1 and customer.preferred_currency is Currency.CDF
    assert customer.contacts[0].name == "Awa" and customer.payment_terms.days == 15
    updated, meta2 = api(world).update_customer(
        world.actor, customer.id, expected_version=1, name="Alpha SARL", nif=None, rccm=None, address=None,
        contacts=None, payment_terms_days=None, payment_terms_label=None, preferred_currency=None,
    )
    assert meta2.version == 2 and updated.name == "Alpha SARL"


def test_contact_without_name_is_refused(world: World) -> None:
    with pytest.raises(SalesValidationError):
        api(world).create_customer(
            world.actor, customer_id=None, name="X", nif=None, rccm=None, address=None,
            contacts=[{"email": "a@b.cd"}], payment_terms_days=None, payment_terms_label=None,
            preferred_currency=None,
        )


def test_too_many_lines_are_refused_before_any_write(world: World) -> None:
    customer = world.customer("Alpha")
    line = {"designation": "x", "quantity": "1", "unit_price_ht": "1", "tax_group": "A"}
    with pytest.raises(SalesValidationError):
        api(world).create_quote(
            world.actor, quote_id=None, customer_id=customer, valid_until=date(2027, 1, 31),
            lines=[line] * (MAX_LINES + 1), currency=None, quote_date=None,
        )
    assert world.q.invoices.list(limit=1).items == ()


def test_document_currency_defaults_to_the_customer_preference(world: World) -> None:
    customer, _ = api(world).create_customer(
        world.actor, customer_id=None, name="Kin", nif=None, rccm=None, address=None, contacts=[],
        payment_terms_days=None, payment_terms_label=None, preferred_currency="CDF",
    )
    quote = api(world).create_quote(
        world.actor, quote_id=None, customer_id=customer.id, valid_until=date(2027, 1, 31),
        lines=[{"designation": "x", "quantity": "1", "unit_price_ht": "1000", "tax_group": "A"}],
        currency=None, quote_date=date(2026, 12, 1),
    )
    assert quote.currency is Currency.CDF


def test_payment_for_an_unknown_customer_is_a_not_found(world: World) -> None:
    with pytest.raises(SalesNotFoundError):
        api(world).record_payment(
            world.actor,
            payment_id=None,
            customer_id=str(uuid.uuid4()),
            amount="5.00",
            currency="USD",
            method="CASH",
            payment_date=None,
            reference=None,
            allocations=[],
        )


def test_unknown_invoice_is_a_not_found_not_a_validation_error(world: World) -> None:
    ghost = str(uuid.uuid4())
    for call in (
        lambda: api(world).issue_invoice(world.actor, ghost),
        lambda: api(world).cancel_invoice(world.actor, ghost, reason="r"),
        lambda: api(world).credit_invoice(world.actor, ghost, reason="r", lines=None, credit_date=None),
        lambda: api(world).invoice_view(world.actor, ghost, as_of=None),
        lambda: api(world).invoice_pdf(world.actor, ghost, as_of=None),
    ):
        with pytest.raises(SalesNotFoundError):
            call()


def test_issue_invoice_returns_the_real_current_version(world: World) -> None:
    customer = world.customer("Alpha")
    draft, meta = api(world).create_draft_invoice(
        world.actor, invoice_id=None, customer_id=customer, due_date=date(2027, 2, 28),
        lines=[{"designation": "x", "quantity": "1", "unit_price_ht": "10", "tax_group": "A"}],
        currency=None, invoice_date=date(2026, 12, 1),
    )
    assert meta.version == 1
    issued, meta2 = api(world).issue_invoice(world.actor, draft.id)
    assert issued.number and meta2.version > meta.version


def test_invoice_line_vat_comes_from_the_configured_tax_group(world: World) -> None:
    customer = world.customer("Alpha")
    base = {"designation": "x", "quantity": "1", "unit_price_ht": "10"}
    draft, _ = api(world).create_draft_invoice(
        world.actor, invoice_id=None, customer_id=customer, due_date=date(2027, 2, 28),
        lines=[{**base, "tax_group": "A"}], currency=None, invoice_date=None,
    )
    assert draft.lines[0].vat_rate == Decimal("0.16")
    with pytest.raises(SalesValidationError):
        api(world).create_draft_invoice(
            world.actor, invoice_id=None, customer_id=customer, due_date=date(2027, 2, 28),
            lines=[{**base, "tax_group": "ZZ"}], currency=None, invoice_date=None,
        )


def test_deposit_requires_exactly_one_of_percent_or_amount(world: World) -> None:
    customer = world.customer("Alpha")
    order = api(world).create_order(
        world.actor, order_id=None, customer_id=customer, currency=None, order_date=None,
        lines=[{"designation": "x", "quantity": "1", "unit_price_ht": "100", "tax_group": "A"}],
    )
    for bad in ({"percent": None, "amount": None}, {"percent": "10", "amount": "5"}):
        with pytest.raises(SalesValidationError):
            api(world).set_order_deposit(world.actor, order.id, **bad)
