"""Brique D6 : profil de l'entreprise (nom, NIF, RCCM, adresse) : lecture, modification, audit.

Les formats de NIF et RCCM sont ``A_VALIDER`` : on ne teste que la longueur et le jeu de caractères.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from httpx import Response
from sqlalchemy import inspect
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from tests.plateforme import api_world as aw
from tests.plateforme import d6_world as d6w
from tests.plateforme.api_helpers import assert_problem
from tests.plateforme.api_world import ADMIN_A, ADMIN_B, READER_A, csrf_headers
from tests.plateforme.d6_world import COMPANY, D6, build, journal, logged_in, tenant_audit_text
from vorpal.core.errors import ValidationError
from vorpal.plateforme.control import migrate, team

# Fixtures (rattachées par nom : pytest les trouve dans ce module).
box = aw.box
strategy = aw.strategy
world = aw.world
d6 = d6w.d6

NOW = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)


def _patch(client: TestClient, csrf: str, body: dict[str, object], version: str | None) -> Response:
    headers = csrf_headers(csrf)
    if version is not None:
        headers["If-Match"] = version
    return client.patch(COMPANY, json=body, headers=headers)


# -- lecture -------------------------------------------------------------------------------------
def test_admin_reads_only_the_company_of_the_session(d6: D6) -> None:
    app = build(d6.world)
    client, _ = logged_in(app, ADMIN_A)
    response = client.get(COMPANY)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["slug"] == "acme" and body["version"] == 1
    assert response.headers["ETag"] == '"v1"' == body["etag"]
    assert set(body) == {
        "id", "slug", "nom", "statut", "nif", "rccm", "adresse", "version", "etag", "updated_at",
    }
    assert d6.world.company_b not in response.text
    other, _ = logged_in(app, ADMIN_B)
    assert other.get(COMPANY).json()["slug"] == "beta"


def test_a_member_without_the_permission_is_refused(d6: D6) -> None:
    app = build(d6.world)
    client, csrf = logged_in(app, READER_A)
    assert_problem(client.get(COMPANY), 403, "permission_denied")
    assert_problem(_patch(client, csrf, {"nom": "X"}, '"v1"'), 403, "permission_denied")


# -- modification ----------------------------------------------------------------------------------
def test_patch_requires_if_match_and_detects_a_stale_version(d6: D6) -> None:
    app = build(d6.world)
    client, csrf = logged_in(app, ADMIN_A)
    assert_problem(_patch(client, csrf, {"nif": "A1234567B"}, None), 428, "precondition_required")
    ok = _patch(client, csrf, {"nif": "A1234567B"}, '"v1"')
    assert ok.status_code == 200, ok.text
    assert ok.json()["nif"] == "A1234567B" and ok.json()["version"] == 2
    assert ok.headers["ETag"] == '"v2"'
    stale = _patch(client, csrf, {"rccm": "CD/LSH/RCCM/21-B-00123"}, '"v1"')
    assert_problem(stale, 412, "version_conflict")
    assert stale.headers["ETag"] == '"v2"'
    assert client.get(COMPANY).json()["rccm"] is None  # rien n'a été écrit


def test_patch_sets_and_clears_fields_and_keeps_the_omitted_ones(d6: D6) -> None:
    app = build(d6.world)
    client, csrf = logged_in(app, ADMIN_A)
    first = _patch(
        client, csrf,
        {"nom": "ACME Sarl", "nif": "A1234567B", "rccm": "CD/LSH/RCCM/21-B-00123",
         "adresse": "12 avenue du Commerce\nLubumbashi"},
        '"v1"',
    )
    assert first.status_code == 200, first.text
    cleared = _patch(client, csrf, {"nif": ""}, '"v2"')
    body = cleared.json()
    assert body["nif"] is None and body["rccm"] == "CD/LSH/RCCM/21-B-00123"
    assert body["nom"] == "ACME Sarl" and body["adresse"].startswith("12 avenue")


@pytest.mark.parametrize(
    "body",
    [
        {"nom": ""},
        {"nom": None},
        {"nif": "<script>"},
        {"nif": "A" * 65},
        {"rccm": "é"},
        {"adresse": "ligne\x00piégée"},
        {"adresse": "x" * 501},
    ],
)
def test_invalid_values_are_refused_with_a_stable_code(d6: D6, body: dict[str, object]) -> None:
    app = build(d6.world)
    client, csrf = logged_in(app, ADMIN_A)
    assert_problem(_patch(client, csrf, body, '"v1"'), 422, "invalid_company_field")


@pytest.mark.parametrize("body", [{"slug": "pirate"}, {"statut": "active"}, {"entreprise_id": "x"}])
def test_the_body_refuses_unknown_fields_and_any_company_identifier(
    d6: D6, body: dict[str, object]
) -> None:
    app = build(d6.world)
    client, csrf = logged_in(app, ADMIN_A)
    assert_problem(_patch(client, csrf, body, '"v1"'), 422, "validation_error")


def test_an_administrator_only_changes_their_own_company(d6: D6) -> None:
    app = build(d6.world)
    client_b, csrf_b = logged_in(app, ADMIN_B)
    assert _patch(client_b, csrf_b, {"nom": "Beta SA"}, '"v1"').status_code == 200
    client_a, _ = logged_in(app, ADMIN_A)
    seen = client_a.get(COMPANY).json()
    assert seen["nom"] == "acme" and seen["version"] == 1


def test_a_patch_without_change_does_not_bump_the_version_nor_write_a_trace(d6: D6) -> None:
    app = build(d6.world)
    client, csrf = logged_in(app, ADMIN_A)
    assert _patch(client, csrf, {"nif": "A1"}, '"v1"').status_code == 200
    before = len(journal(d6.world, "company.update"))
    same = _patch(client, csrf, {"nif": "A1"}, '"v2"')
    assert same.status_code == 200 and same.json()["version"] == 2
    assert len(journal(d6.world, "company.update")) == before


def test_every_company_write_is_audited_without_secrets(d6: D6) -> None:
    app = build(d6.world)
    client, csrf = logged_in(app, ADMIN_A)
    response = _patch(client, csrf, {"nif": "A1234567B", "adresse": "Lubumbashi"}, '"v1"')
    assert response.status_code == 200
    (row,) = journal(d6.world, "company.update")
    assert row.entreprise_id == d6.world.company_a
    assert row.acteur_id == d6.ids[ADMIN_A]
    assert row.details["champs"] == ["adresse", "nif"]
    assert row.details["avant"] == {"adresse": None, "nif": None}
    assert row.details["apres"] == {"adresse": "Lubumbashi", "nif": "A1234567B"}
    assert row.details["request_id"] == response.headers["X-Request-ID"]
    assert "company.update" in tenant_audit_text(d6.world, d6.world.company_a)


# -- validation (sans base) ------------------------------------------------------------------------
@pytest.mark.parametrize("value", ["A1234567B", "CD/LSH/RCCM/21-B-00123", "01 23.45_6/7-8"])
def test_identification_numbers_accept_letters_digits_and_separators(value: str) -> None:
    assert team.validate_profile_value("nif", f"  {value} ") == value


def test_blank_optional_fields_become_null_but_the_name_is_mandatory() -> None:
    assert team.validate_profile_value("rccm", "   ") is None
    assert team.validate_profile_value("adresse", None) is None
    with pytest.raises(ValidationError):
        team.validate_profile_value("nom", "  ")
    with pytest.raises(ValidationError):
        team.validate_profile_value("telephone", "1")


# -- reprise d'un profil JSON existant ---------------------------------------------------------------
def test_json_import_fills_empty_fields_only_and_is_idempotent(d6: D6) -> None:
    data = {
        "name": "ACME Sarl", "NIF": "A1234567B", "RCCM": "CD/LSH/RCCM/21-B-00123",
        "address": "Lubumbashi", "logo": "logo.png",
    }
    with Session(d6.world.control) as db:
        result, ignored = team.import_company_profile(db, slug="acme", data=data, now=NOW)
        db.commit()
        assert result.changed and ignored == ["logo"]
        assert result.profile.nom == "acme"  # le nom déjà présent n'est pas écrasé
        assert (result.profile.nif, result.profile.version) == ("A1234567B", 2)
        again, _ = team.import_company_profile(db, slug="acme", data=data, now=NOW)
        assert not again.changed and again.profile.version == 2
        forced, _ = team.import_company_profile(
            db, slug="acme", data=data, now=NOW, overwrite=True
        )
        db.commit()
        assert forced.profile.nom == "ACME Sarl"
    assert len(journal(d6.world, "company.import")) == 2


# -- migration 0005 ----------------------------------------------------------------------------------
def test_migration_0005_adds_the_columns_and_goes_back(engine: Engine) -> None:
    migrate.upgrade(engine)
    names = {c["name"] for c in inspect(engine).get_columns("entreprises")}
    assert {"nif", "rccm", "adresse", "version"} <= names
    assert {"version", "modifie_le"} <= {c["name"] for c in inspect(engine).get_columns("appartenances")}
    migrate.downgrade(engine, "0004")
    assert migrate.current_revision(engine) == "0004"
    assert not {"nif", "rccm", "adresse", "version"} & {
        c["name"] for c in inspect(engine).get_columns("entreprises")
    }
    assert not {"version", "modifie_le"} & {
        c["name"] for c in inspect(engine).get_columns("appartenances")
    }
    migrate.upgrade(engine)
    assert migrate.current_revision(engine) == "0005"
