"""Brique H2 : modèles et correspondance (bibliothèque pure, sans base)."""

from __future__ import annotations

import inspect
import io
import json
from pathlib import Path

import openpyxl
import pytest

from vorpal.modules.achats.domain.suppliers import SupplierContact
from vorpal.modules.achats.services.suppliers import SupplierService
from vorpal.modules.stock.services.items import ItemService
from vorpal.modules.ventes.domain.customers import ContactPerson
from vorpal.modules.ventes.services.customers import CustomerService
from vorpal.plateforme.imports.errors import ImportRefused
from vorpal.plateforme.imports.mapping import aliases, propose
from vorpal.plateforme.imports.readers import read_file
from vorpal.plateforme.imports.templates import TEMPLATES, build_template, header, neutralize

ROOT = Path(__file__).resolve().parents[2]
SERVICES = {
    "customers": (CustomerService.create_customer, ContactPerson),
    "suppliers": (SupplierService.create_supplier, SupplierContact),
    "articles": (ItemService.create_item, None),
}
CUSTOMERS = TEMPLATES["customers"]


@pytest.mark.parametrize("model", list(TEMPLATES))
def test_every_field_is_accepted_by_the_business_service(model: str) -> None:
    service, contact = SERVICES[model]
    accepted = set(inspect.signature(service).parameters)
    for item in TEMPLATES[model].fields:
        if item.param.startswith("contact."):
            assert contact is not None
            assert item.param.removeprefix("contact.") in inspect.signature(contact).parameters
        else:
            assert item.param in accepted, item.param
    # Un paramètre obligatoire du service est une colonne obligatoire du modèle.
    mandatory = {
        n for n, p in inspect.signature(service).parameters.items()
        if p.default is p.empty and n not in ("self", "actor")
    }
    assert mandatory <= {f.param for f in TEMPLATES[model].fields if f.required}


@pytest.mark.parametrize("model", list(TEMPLATES))
def test_two_fields_never_share_a_spelling(model: str) -> None:
    seen: dict[str, str] = {}
    for item in TEMPLATES[model].fields:
        for spelling in aliases(item):
            assert seen.setdefault(spelling, item.key) == item.key, spelling


@pytest.mark.parametrize("language", ["fr", "en"])
@pytest.mark.parametrize("model", list(TEMPLATES))
def test_generated_template_is_read_back_and_fully_mapped(model: str, language: str) -> None:
    template = TEMPLATES[model]
    data = build_template(template, language)  # type: ignore[arg-type]
    document = read_file(data, "modele.xlsx")
    first = document.sheets[0]
    assert list(first.headers) == [header(f, language) for f in template.fields]  # type: ignore[arg-type]
    assert first.row_count == 0 and not document.warnings  # aucun exemple dans les données
    result = propose(template, first.headers)
    assert [c for c, _ in result.columns.values()] == list(range(len(template.fields)))
    assert not result.unmatched and not result.missing_required and not result.ambiguous
    workbook = openpyxl.load_workbook(io.BytesIO(data))
    assert len(workbook.sheetnames) == 2
    assert not any(c.data_type == "f" for s in workbook for row in s.iter_rows() for c in row)


def test_headers_with_case_accents_spaces_and_punctuation() -> None:
    result = propose(CUSTOMERS, ["  RAISON-SOCIALE ", "N.I.F.", "telephone", "E-Mail", "Delai de  paiement"])
    assert {k: c for k, (c, _) in result.columns.items() if c is not None} == {
        "name": 0, "nif": 1, "contact_phone": 2, "contact_email": 3, "payment_terms_days": 4,
    }
    english = propose(TEMPLATES["articles"], ["SKU", "Item_Name", "UOM"])
    assert [english.columns[k][0] for k in ("code", "name", "unit")] == [0, 1, 2]


def test_missing_extra_empty_and_no_columns() -> None:
    result = propose(TEMPLATES["articles"], ["Désignation", "", "Couleur", "   "])
    assert result.missing_required == ("code",)
    assert result.unmatched == (1, 2, 3)
    empty = propose(TEMPLATES["articles"], [])
    assert empty.missing_required == ("code", "name") and empty.unmatched == ()


def test_near_spellings_are_not_guessed() -> None:
    assert propose(CUSTOMERS, ["Nomm", "Adress"]).unmatched == (0, 1)


def test_ambiguity_proposes_nothing_until_the_user_chooses() -> None:
    headers = ["Nom", "Raison sociale", "Nom"]
    result = propose(CUSTOMERS, headers)
    assert result.columns["name"] == (None, None) and result.ambiguous["name"] == (0, 1, 2)
    chosen = propose(CUSTOMERS, headers, {"name": 1})
    assert chosen.columns["name"] == (1, "manual") and chosen.unmatched == (0, 2)


def test_user_choice_wins_and_can_remove_a_proposal() -> None:
    moved = propose(CUSTOMERS, ["Nom", "NIF"], {"rccm": 0})
    assert moved.columns["rccm"] == (0, "manual") and moved.columns["name"] == (None, None)
    removed = propose(CUSTOMERS, ["Nom", "NIF"], {"nif": None})
    assert removed.columns["nif"] == (None, None) and removed.unmatched == (1,)


@pytest.mark.parametrize("choices", [{"inconnu": 0}, {"name": 2}, {"name": -1}, {"name": 0, "nif": 0}])
def test_invalid_choices_are_refused(choices: dict[str, int]) -> None:
    with pytest.raises(ImportRefused) as refused:
        propose(CUSTOMERS, ["Nom", "NIF"], choices)
    assert refused.value.code == "invalid_mapping"


def test_neutralisation_follows_the_contract() -> None:
    cases = json.loads((ROOT / "docs/contrats/neutralisation_formules.json").read_text(encoding="utf-8"))
    for case in cases:
        if case["nature"] == "texte":
            assert neutralize(case["entree"]) == case["attendu"]
    for template in TEMPLATES.values():
        for item in template.fields:
            for text in (item.fr, item.en, item.help_fr, item.help_en, item.example):
                assert neutralize(text) == text  # rien n'est altéré dans nos propres textes
