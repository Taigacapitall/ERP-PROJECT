"""Brique H3 : règles d'analyse (pures)."""

from __future__ import annotations

import inspect
from decimal import Decimal
from typing import Any

import pytest

from vorpal.core.money import Currency
from vorpal.modules.achats.adapters.persistence import import_reader as supplier_reader
from vorpal.modules.achats.services.suppliers import SupplierService
from vorpal.plateforme.imports.templates import TEMPLATES
from vorpal.plateforme.imports.validation import Mode, analyze, fingerprint, parse_decimal

LIMITS = {"code": 64, "name": 255, "unit": 32, "category": 128, "max_quantity_decimals": 6, "max_quantity": 10**12}
DEFAULTS = {
    "customers": {"payment_terms_days": "30", "preferred_currency": "USD"},
    "suppliers": {"payment_terms_days": "30", "preferred_currency": "USD"},
    "articles": {"unit": "unite", "currency": "USD", "quantity_decimals": "3"},
}


def record(code: str, *, contacts: Any = (), deleted: bool = False, **values: str | None) -> dict[str, Any]:
    return {"id": code, "deleted": deleted, "active": True, "version": 1, "values": values, "contacts": list(contacts)}


def run(model: str, rows: list[dict[str, str]], records: Any = (), mode: Mode = "add_only") -> list[Any]:
    keys = [f.key for f in TEMPLATES[model].fields]
    columns = {k: i for i, k in enumerate(keys)}
    table = [[r.get(k, "") for k in keys] for r in rows]
    return analyze(TEMPLATES[model], mode, columns, table, list(records), DEFAULTS[model], LIMITS).lines


def codes(line: Any) -> list[str]:
    return [p["code"] for p in line.problems]


@pytest.mark.parametrize(
    ("text", "expected"),
    [("12", "12"), ("12,5", "12.5"), ("12.5", "12.5"), ("1 000,25", "1000.25"), ("1\u202f000", "1000")],
)
def test_decimal_accepts_comma_and_thousand_spaces(text: str, expected: str) -> None:
    assert parse_decimal(text) == Decimal(expected)


@pytest.mark.parametrize("text", ["1.234,5", "1,234.5", "-1", "+1", "1e3", "12,", ",5", "1 00", "abc", "NaN"])
def test_decimal_refuses_any_doubt(text: str) -> None:
    assert parse_decimal(text) is None


def test_required_formats_and_contact_name() -> None:
    lines = run("suppliers", [
        {"name": "Sans code"},
        {"code": "F2"},
        {"code": "F3", "name": "N", "payment_terms_days": "3,5", "preferred_currency": "EUR"},
        {"code": "x" * 65, "name": "N"},
        {"code": "F5", "name": "#REF!"},
        {"code": "F6", "name": "N", "contact_phone": "099"},
        {"code": "F7", "name": "N", "preferred_currency": "cdf", "contact_name": "P", "contact_email": "faux"},
    ])
    assert [x.action for x in lines] == ["reject"] * 6 + ["create"]
    assert codes(lines[0]) == ["required"] and codes(lines[1]) == ["required"]
    assert set(codes(lines[2])) == {"invalid_integer", "invalid_currency"}
    assert codes(lines[3]) == ["too_long"]
    assert "formula_error" in codes(lines[4])
    assert codes(lines[5]) == ["contact_name_required"]
    assert codes(lines[6]) == ["invalid_email"] and lines[6].data["preferred_currency"] == "CDF"


def test_line_numbers_skip_blank_rows() -> None:
    keys = [f.key for f in TEMPLATES["articles"].fields]
    rows = [["A", "a", "", "", "", "", ""], [""] * 7, ["B", "b", "", "", "", "", ""]]
    result = analyze(TEMPLATES["articles"], "add_only", {k: i for i, k in enumerate(keys)}, rows, [], DEFAULTS["articles"], LIMITS)
    assert [x.number for x in result.lines] == [2, 4] and result.blank_lines == 1


def test_duplicates_in_file_reject_every_occurrence() -> None:
    lines = run("articles", [{"code": "A", "name": "1"}, {"code": " A ", "name": "2"}, {"code": "a", "name": "3"}])
    assert [x.action for x in lines] == ["reject", "reject", "create"]
    lines = run("customers", [{"name": "Société X"}, {"name": "societe x"}, {"name": "Y", "nif": "A1"}, {"name": "Z", "nif": "a-1"}])
    assert [x.action for x in lines] == ["reject"] * 4
    existing = [record("C1", name="Un", nif="N1")]
    lines = run("customers", [{"code": "C1", "name": "Un"}, {"name": "Autre", "nif": "N1"}], existing, "update")
    assert all("duplicate_in_file" in codes(x) for x in lines)


def test_codeless_customer_is_not_created_next_to_the_same_identity() -> None:
    lines = run("customers", [{"code": "C5", "name": "X"}, {"name": "x"}])
    assert [x.action for x in lines] == ["create", "reject"]
    lines = run("customers", [{"name": "Y", "nif": "1"}, {"name": "Y"}])
    assert [x.action for x in lines] == ["reject", "reject"]


def test_customer_without_code_is_matched_by_nif_never_by_name() -> None:
    existing = [record("C1", name="Alpha", nif="N1"), record("C2", name="Beta", nif="N2"), record("C3", name="Bis", nif="N2")]
    lines = run("customers", [{"name": "Nouveau nom", "nif": "n 1"}, {"name": "Beta"}, {"name": "Q", "nif": "N2"}], existing, "update")
    assert lines[0].action == "update" and lines[0].existing_id == "C1" and "matched_by_nif" in codes(lines[0])
    assert lines[1].action == "skip" and codes(lines[1]) == ["possible_duplicate"] and lines[1].existing_id is None
    assert lines[2].action == "reject" and codes(lines[2]) == ["ambiguous_match"]


def test_deleted_code_stays_reserved() -> None:
    (line,) = run("customers", [{"code": "C9", "name": "N"}], [record("C9", deleted=True, name="Vieux")], "update")
    assert line.action == "reject" and codes(line) == ["code_deleted"]


def test_add_only_never_touches_existing_and_update_keeps_empty_cells() -> None:
    existing = [record("F1", name="Ancien", nif="N", address="Rue", payment_terms_days="30", preferred_currency="USD")]
    row = [{"code": "F1", "name": "Nouveau"}]
    (line,) = run("suppliers", row, existing)
    assert (line.action, line.data, line.differences) == ("skip", {}, [])
    (line,) = run("suppliers", row, existing, "update")
    assert line.action == "update" and line.data == {"name": "Nouveau"}
    assert line.differences == [{"field": "name", "before": "Ancien", "after": "Nouveau"}]
    assert line.existing_fingerprint == fingerprint(existing[0])


def test_frozen_article_fields_and_supplier_contacts_are_not_updated() -> None:
    article = record("A1", name="N", unit="kg", currency="USD", quantity_decimals="1", category="", reorder_threshold="10")
    (line,) = run("articles", [{"code": "A1", "name": "N", "unit": "m", "reorder_threshold": "10,0"}], [article], "update")
    assert line.action == "skip" and set(codes(line)) == {"field_not_updatable", "unchanged"}
    (line,) = run("articles", [{"code": "A1", "name": "N", "reorder_threshold": "1,25"}], [article], "update")
    assert line.action == "reject" and codes(line) == ["too_many_decimals"]
    supplier = record("F1", name="N")
    (line,) = run("suppliers", [{"code": "F1", "name": "N", "contact_name": "P"}], [supplier], "update")
    assert line.action == "skip" and "contact_not_updatable" in codes(line)


def test_customer_payment_label_follows_the_service() -> None:
    base = record("C1", name="N", payment_terms_days="30", payment_terms_label="Comptant")
    (line,) = run("customers", [{"code": "C1", "name": "N", "payment_terms_days": "30"}], [base], "update")
    assert line.action == "skip"
    (line,) = run("customers", [{"code": "C1", "name": "N", "payment_terms_days": "45"}], [base], "update")
    assert line.data == {"payment_terms_days": "45"}
    assert {"field": "payment_terms_label", "before": "Comptant", "after": "Net 45 jours"} in line.differences
    row = {"code": "C1", "name": "N", "payment_terms_days": "45", "payment_terms_label": "Comptant"}
    (line,) = run("customers", [row], [base], "update")
    # Le libellé inchangé doit être repassé au service, sinon il serait recalculé.
    assert line.data["payment_terms_label"] == "Comptant"
    assert [d["field"] for d in line.differences] == ["payment_terms_days"]


def test_customer_contacts_are_merged_never_removed() -> None:
    contacts = [{"name": "Ana", "email": "a@x.cd", "phone": None, "role": None}, {"name": "Bo", "email": None, "phone": None, "role": None}]
    base = record("C1", name="N", contacts=contacts)
    (line,) = run("customers", [{"code": "C1", "name": "N", "contact_name": "ana", "contact_phone": "099"}], [base], "update")
    assert line.data["contacts"] == [{"name": "Ana", "email": "a@x.cd", "phone": "099", "role": None}, contacts[1]]
    (line,) = run("customers", [{"code": "C1", "name": "N", "contact_name": "Cy"}], [base], "update")
    assert [c["name"] for c in line.data["contacts"]] == ["Ana", "Bo", "Cy"]


def test_supplier_defaults_match_the_service_signature() -> None:
    parameters = inspect.signature(SupplierService.create_supplier).parameters
    assert parameters["payment_terms_days"].default == supplier_reader.DEFAULT_PAYMENT_DAYS
    assert parameters["preferred_currency"].default == supplier_reader.DEFAULT_CURRENCY == Currency.USD
