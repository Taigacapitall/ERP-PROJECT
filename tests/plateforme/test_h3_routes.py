"""Brique H3 : zone d'attente, de bout en bout. Bases d'entreprise sur SQLite ET PostgreSQL réel."""

from __future__ import annotations

import csv
import io
import json
import logging
import os
import time
from collections.abc import Iterator
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import inspect, text
from sqlalchemy.orm import Session

from tests.plateforme import api_world as aw
from tests.plateforme.api_helpers import assert_problem
from tests.plateforme.api_world import (
    ADMIN_A,
    ADMIN_B,
    NOBODY_A,
    READER_A,
    World,
    build_app,
    csrf_headers,
    login_ok,
    new_client,
)
from tests.plateforme.conftest import GOOD_PASSWORD
from tests.plateforme.test_runtime import RecordingStrategy, set_company
from vorpal.core.money import Currency
from vorpal.core.security import Role, User
from vorpal.modules.ventes.domain.customers import ContactPerson
from vorpal.plateforme.api.guards import tenant_routes
from vorpal.plateforme.api.routes import import_batches
from vorpal.plateforme.control.models import Appartenance
from vorpal.plateforme.control.models import Role as RoleRow
from vorpal.plateforme.control.users import create_user
from vorpal.plateforme.imports import staging
from vorpal.plateforme.jobs.context import JobContext
from vorpal.plateforme.jobs.handlers import IMPORTS_PURGE, purge_import_batches
from vorpal.plateforme.jobs.queue import TaskQueue
from vorpal.plateforme.security.passwords import PasswordService
from vorpal.plateforme.tenancy.strategy import PostgresDedicatedStrategy

box = aw.box
world = aw.world

BATCHES = "/api/v1/imports/batches"
ACTOR = User("u", "h3", (Role("tout", frozenset(
    {"ventes.create", "ventes.view", "achats.create", "achats.view", "stock.create", "stock.view"}
)),))


@pytest.fixture(params=["sqlite", "postgresql"])
def strategy(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[Any]:
    if request.param == "sqlite":
        yield RecordingStrategy(tmp_path)
        return
    url = os.environ.get("VORPAL_TEST_DATABASE_URL")
    if not url:
        pytest.skip("VORPAL_TEST_DATABASE_URL non définie (tests PostgreSQL ignorés)")
    real = PostgresDedicatedStrategy(url)
    for name in ("vorpal_acme", "vorpal_beta"):
        real.drop(name)
    yield real
    for name in ("vorpal_acme", "vorpal_beta"):
        real.drop(name)


# -- assistants ----------------------------------------------------------------------------------
def activate(world: World, *modules: str, company: str | None = None) -> None:
    for company_id in [company] if company else [world.company_a, world.company_b]:
        set_company(world.control, company_id, modules_actifs=list(modules or ("ventes", "achats", "stock")))
        world.runtime.invalidate(company_id)


def client_of(world: World, email: str = ADMIN_A) -> tuple[TestClient, dict[str, str]]:
    client = new_client(build_app(world, import_batches.router))
    return client, csrf_headers(login_ok(client, email))


def csv_bytes(*rows: list[str]) -> bytes:
    buffer = io.StringIO()
    csv.writer(buffer, delimiter=";").writerows(rows)
    return buffer.getvalue().encode("utf-8")


def send(client: TestClient, headers: dict[str, str], template: str, data: bytes, **params: str) -> Any:
    return client.post(
        BATCHES, params={"template": template, **params}, files={"file": ("f.csv", data)}, headers=headers
    )


def preview(client: TestClient, headers: dict[str, str], template: str, data: bytes, **params: str) -> Any:
    response = send(client, headers, template, data, **params)
    assert response.status_code == 201, response.text
    return response.json()


def lines(client: TestClient, batch: str, **params: Any) -> list[dict[str, Any]]:
    response = client.get(f"{BATCHES}/{batch}/lines", params={"limit": 200, **params})
    assert response.status_code == 200, response.text
    return list(response.json()["items"])


def snapshot(world: World, company: str) -> dict[str, list[tuple[Any, ...]]]:
    """Contenu de TOUTES les tables de l'entreprise, sauf la zone d'attente et la piste d'audit."""
    with world.runtime.acquire(company) as tenant:
        names = [
            n for n in inspect(tenant.engine).get_table_names()
            if not n.startswith(("plateforme_import_", "plateforme_audit"))
        ]
        with tenant.engine.connect() as conn:
            return {n: sorted((tuple(r) for r in conn.execute(text(f'SELECT * FROM "{n}"'))), key=repr) for n in names}


def reader_records(world: World, company: str, module: str) -> dict[str, dict[str, Any]]:
    with world.runtime.acquire(company) as tenant:
        reader = tenant.module(module).import_reader  # type: ignore[attr-defined]
        return {r["id"]: r for r in reader.records()}


def seed(world: World, company: str) -> None:
    with world.runtime.acquire(company) as tenant:
        tenant.module("ventes").customer_service.create_customer(  # type: ignore[attr-defined]
            ACTOR, customer_id="C1", name="Client Un", nif="N1", payment_terms_label="Comptant",
            contacts=[ContactPerson("Ana", email="ana@x.cd"), ContactPerson("Bo")],
        )  # fmt: skip
        tenant.module("achats").supplier_service.create_supplier(ACTOR, "F1", "Fournisseur Un", nif="NF1")  # type: ignore[attr-defined]
        tenant.module("stock").item_service.create_item(  # type: ignore[attr-defined]
            ACTOR, "A1", "Article Un", unit="kg", quantity_decimals=2, reorder_threshold="5"
        )


CUSTOMERS = csv_bytes(
    ["Code", "Nom", "NIF", "Délai de paiement (jours)", "Nom du contact", "Téléphone du contact", "Couleur"],
    ["C1", "Client Un bis", "", "45", "Ana", "099", "bleu"],
    ["C2", "Client Deux", "N2", "", "Zoé", "", ""],
    ["", "Client Trois", "", "15", "", "", ""],
)
SUPPLIERS = csv_bytes(
    ["Code", "Nom", "Adresse", "Devise"],
    ["F1", "Fournisseur Un", "Avenue 2", "cdf"],
    ["F2", "Fournisseur Deux", "", ""],
)
ARTICLES = csv_bytes(
    ["Code article", "Désignation", "Unité", "Seuil de réapprovisionnement", "Catégorie"],
    ["A1", "Article Un", "m", "7,5", "Divers"],
    ["A2", "Article Deux", "", "1 000,125", ""],
)
FILES = {"customers": CUSTOMERS, "suppliers": SUPPLIERS, "articles": ARTICLES}
MODULE_OF = {"customers": "ventes", "suppliers": "achats", "articles": "stock"}


# -- aucune écriture métier -----------------------------------------------------------------------
def test_nothing_is_written_before_confirmation(world: World) -> None:
    activate(world)
    seed(world, world.company_a)
    before = snapshot(world, world.company_a)
    assert before["ventes_customers"] and before["achats_suppliers"] and before["stock_items"]
    client, headers = client_of(world)
    for mode in ("add_only", "update"):
        for template, data in FILES.items():
            batch = preview(client, headers, template, data, mode=mode)
            assert batch["state"] == "ready"
            lines(client, batch["id"])
            assert client.get(f"{BATCHES}/{batch['id']}/report.csv").status_code == 200
            assert client.post(f"{BATCHES}/{batch['id']}/cancel", headers=headers).status_code == 200
    assert snapshot(world, world.company_a) == before


def test_modes_differences_and_unmatched_columns(world: World) -> None:
    activate(world)
    seed(world, world.company_a)
    client, headers = client_of(world)
    batch = preview(client, headers, "customers", CUSTOMERS)
    assert batch["mode"] == "add_only"
    assert batch["unmatched"] == [{"index": 6, "header": "Couleur"}]
    assert batch["counts"] == {
        "total": 3, "create": 2, "update": 0, "skip": 1, "reject": 0, "with_warnings": 1, "blank_lines": 0,
    }  # fmt: skip
    first = lines(client, batch["id"])[0]
    assert first["action"] == "skip" and first["differences"] == []
    assert [p["code"] for p in first["problems"]] == ["already_exists"]

    batch = preview(client, headers, "customers", CUSTOMERS, mode="update")
    first = lines(client, batch["id"])[0]
    assert first["action"] == "update" and first["existing_id"] == "C1"
    assert {d["field"]: (d["before"], d["after"]) for d in first["differences"]} == {
        "name": ("Client Un", "Client Un bis"),
        "payment_terms_days": ("30", "45"),
        "payment_terms_label": ("Comptant", "Net 45 jours"),
        "contact_name": ("Ana / ana@x.cd /  / ", "Ana / ana@x.cd / 099 / "),
    }
    assert [x["line"] for x in lines(client, batch["id"], action="create")] == [3, 4]


# -- fidélité de l'aperçu : on exécute le plan avec les VRAIS services -----------------------------
def apply_plan(world: World, template: str, planned: list[dict[str, Any]]) -> None:
    """Doublure de H4 (tests seulement) : passe ``values`` et ``contacts`` aux services existants."""
    with world.runtime.acquire(world.company_a) as tenant:
        for line in planned:
            if line["action"] not in ("create", "update"):
                continue
            data: dict[str, Any] = dict(line["values"])
            for key in ("payment_terms_days", "quantity_decimals"):
                if key in data:
                    data[key] = int(data[key])
            for key in ("preferred_currency", "currency"):
                if key in data:
                    data[key] = Currency(data[key])
            if template == "customers":
                service = tenant.module("ventes").customer_service  # type: ignore[attr-defined]
                if line["contacts"]:
                    data["contacts"] = [ContactPerson(**c) for c in line["contacts"]]
                if line["action"] == "create":
                    service.create_customer(ACTOR, **data)
                else:
                    service.update_customer(ACTOR, line["existing_id"], **data)
            elif template == "suppliers":
                service = tenant.module("achats").supplier_service  # type: ignore[attr-defined]
                if line["action"] == "create":
                    service.create_supplier(ACTOR, **data)
                else:
                    service.update_supplier(ACTOR, line["existing_id"], **data)
            else:
                service = tenant.module("stock").item_service  # type: ignore[attr-defined]
                if line["action"] == "create":
                    service.create_item(ACTOR, **data)
                else:
                    service.update_item(ACTOR, line["existing_id"], **data)


@pytest.mark.parametrize("template", ["customers", "suppliers", "articles"])
def test_preview_matches_what_the_services_really_do(world: World, template: str) -> None:
    activate(world)
    seed(world, world.company_a)
    module = MODULE_OF[template]
    client, headers = client_of(world)
    batch = preview(client, headers, template, FILES[template], mode="update")
    planned = lines(client, batch["id"])
    assert {"create", "update"} <= {x["action"] for x in planned} and batch["counts"]["reject"] == 0
    before = reader_records(world, world.company_a, module)
    apply_plan(world, template, planned)
    after = reader_records(world, world.company_a, module)
    assert len(after) == len(before) + batch["counts"]["create"]
    for line in planned:
        if line["action"] == "update":
            old, new = before[line["existing_id"]], after[line["existing_id"]]
            changed = {k for k in old["values"] if old["values"][k] != new["values"][k]}
            announced = {d["field"] for d in line["differences"]}
            assert changed == announced - {"contact_name"}
            for diff in line["differences"]:
                if diff["field"] != "contact_name":
                    assert new["values"][diff["field"]] == diff["after"]
            assert (old["contacts"] != new["contacts"]) == ("contact_name" in announced)
        elif line["action"] == "create":
            (new_id,) = [i for i in set(after) - set(before) if after[i]["values"]["name"] == line["name"]]
            for key, value in line["values"].items():
                if key in after[new_id]["values"]:
                    stored = after[new_id]["values"][key]
                    if key == "reorder_threshold":
                        assert Decimal(str(stored)) == Decimal(value)
                    else:
                        assert stored == value, key
    # Rejouer le même fichier après exécution : plus rien à faire.
    again = preview(client, headers, template, FILES[template], mode="update")
    if template != "customers":  # un client sans code est alors reconnu comme doublon probable, pas recréé
        assert again["counts"]["skip"] == again["counts"]["total"]
    else:
        assert again["counts"]["create"] == 0 and again["counts"]["update"] == 0


def test_h3_keeps_what_h4_needs_to_detect_a_change(world: World) -> None:
    activate(world)
    seed(world, world.company_a)
    client, headers = client_of(world)
    batch = preview(client, headers, "customers", CUSTOMERS, mode="update")
    with world.runtime.acquire(world.company_a) as tenant:
        (first, second, _) = staging.read_lines(tenant.engine, batch["id"], after=0, limit=10)
    assert first.existing_version == 1 and len(str(first.existing_fingerprint)) == 64
    assert second.existing_fingerprint is None


# -- refus ----------------------------------------------------------------------------------------
def test_file_level_refusals_and_manual_mapping(world: World) -> None:
    activate(world)
    client, headers = client_of(world)
    odd = csv_bytes(["Truc", "Machin"], ["A1", "Nom"])
    body = assert_problem(send(client, headers, "articles", odd), 422, "missing_required_columns")
    assert body["fields"] == ["code", "name"]
    batch = preview(client, headers, "articles", odd, choices=json.dumps({"code": 0, "name": 1}))
    assert batch["counts"]["create"] == 1 and batch["unmatched"] == []
    for bad in ('{"name": 9}', '{"name": "0"}', '{"name": true}', "[1]", "x"):
        assert_problem(send(client, headers, "articles", odd, choices=bad), 422, "invalid_mapping")
    assert_problem(send(client, headers, "articles", csv_bytes(["Code article", "Désignation"])), 422, "no_data_rows")
    assert_problem(send(client, headers, "inconnu", odd), 404, "template_not_found")
    assert send(client, headers, "articles", odd, mode="replace").status_code == 422
    assert client.get(BATCHES).json()["batches"][0]["id"] == batch["id"]
    assert_problem(client.get(f"{BATCHES}/absent"), 404, "batch_not_found")


def test_line_pages_are_complete_and_bounded(world: World) -> None:
    activate(world)
    client, headers = client_of(world)
    rows = [["Code article", "Désignation"]] + [[f"P{i}", "n"] for i in range(5)]
    batch = preview(client, headers, "articles", csv_bytes(*rows))
    seen: list[int] = []
    after: int | None = 0
    while after is not None:
        page = client.get(f"{BATCHES}/{batch['id']}/lines", params={"after": after, "limit": 2}).json()
        seen += [x["line"] for x in page["items"]]
        after = page["next_after"]
    assert seen == [2, 3, 4, 5, 6]
    assert client.get(f"{BATCHES}/{batch['id']}/lines", params={"limit": 201}).status_code == 422


def test_report_is_complete_and_neutralised(world: World) -> None:
    activate(world)
    client, headers = client_of(world)
    data = csv_bytes(
        ["Code article", "Désignation", "=CMD()"],
        ["=1+1", "@nom", "x"],
        ["", "-2", "y"],
    )
    batch = preview(client, headers, "articles", data)
    response = client.get(f"{BATCHES}/{batch['id']}/report.csv")
    assert response.headers["content-type"].startswith("text/csv")
    assert "attachment" in response.headers["content-disposition"]
    rows = list(csv.reader(io.StringIO(response.content.decode("utf-8-sig")), delimiter=";"))
    assert rows[0] == list(staging.REPORT_HEADER)
    assert rows[1][0] == "colonne_non_reconnue" and rows[1][4] == "'=CMD()"
    assert {r[1] for r in rows[2:]} == {"2", "3"}
    assert any(r[3] == "'=1+1" for r in rows) and any(r[5] == "required" for r in rows)
    assert not any(cell.startswith(("=", "+", "-", "@")) for row in rows for cell in row)


# -- annulation, expiration, purge ------------------------------------------------------------------
def stored_lines(world: World, company: str) -> int:
    with world.runtime.acquire(company) as tenant, tenant.engine.connect() as conn:
        return int(conn.execute(text("SELECT count(*) FROM plateforme_import_lignes")).scalar_one())


def test_cancel_erases_lines_and_is_repeatable(world: World) -> None:
    activate(world)
    client, headers = client_of(world)
    batch = preview(client, headers, "articles", ARTICLES)
    assert stored_lines(world, world.company_a) == 2
    for _ in range(2):
        response = client.post(f"{BATCHES}/{batch['id']}/cancel", headers=headers)
        assert response.status_code == 200 and response.json()["state"] == "cancelled"
    assert stored_lines(world, world.company_a) == 0
    for suffix in ("lines", "report.csv"):
        assert_problem(client.get(f"{BATCHES}/{batch['id']}/{suffix}"), 409, "batch_cancelled")
    with world.runtime.acquire(world.company_a) as tenant:
        assert tenant.audit.verify_chain()  # type: ignore[attr-defined]


def test_expiry_and_purge_job(world: World) -> None:
    activate(world)
    client, headers = client_of(world)
    batch = preview(client, headers, "articles", ARTICLES)
    world.clock.advance(hours=25)
    client, headers = client_of(world)
    assert client.get(f"{BATCHES}/{batch['id']}").json()["state"] == "expired"
    assert_problem(client.get(f"{BATCHES}/{batch['id']}/lines"), 410, "batch_expired")
    assert_problem(client.post(f"{BATCHES}/{batch['id']}/cancel", headers=headers), 410, "batch_expired")

    class Engines:
        def open(self, entreprise_id: str) -> Any:
            return _opened(world, entreprise_id)

    queue = TaskQueue(world.control, clock=world.clock)
    queue.enqueue(IMPORTS_PURGE, entreprise_id=world.company_a)
    task = queue.claim("w", lease=timedelta(minutes=5))
    assert task is not None
    ctx = JobContext(task=task, control=world.control, clock=world.clock, tenants=Engines())
    assert purge_import_batches(ctx) == {"expired": 1, "lines": 2, "batches": 0}
    assert purge_import_batches(ctx) == {"expired": 0, "lines": 0, "batches": 0}
    world.clock.advance(days=31)
    assert purge_import_batches(ctx) == {"expired": 0, "lines": 0, "batches": 1}


class _opened:
    def __init__(self, world: World, company: str) -> None:
        self._lease = world.runtime.acquire(company)

    def __enter__(self) -> Any:
        return self._lease.__enter__().engine

    def __exit__(self, *args: Any) -> None:
        self._lease.__exit__(*args)


def test_open_batches_are_limited(world: World) -> None:
    activate(world)
    client, headers = client_of(world)
    made = [preview(client, headers, "articles", ARTICLES)["id"] for _ in range(staging.MAX_OPEN_BATCHES)]
    assert_problem(send(client, headers, "articles", ARTICLES), 409, "too_many_open_batches")
    client.post(f"{BATCHES}/{made[0]}/cancel", headers=headers)
    preview(client, headers, "articles", ARTICLES)


# -- isolation et droits ----------------------------------------------------------------------------
def test_a_batch_is_visible_in_its_company_only(world: World) -> None:
    activate(world)
    seed(world, world.company_a)
    a, headers_a = client_of(world, ADMIN_A)
    b, headers_b = client_of(world, ADMIN_B)
    batch = preview(a, headers_a, "customers", CUSTOMERS)
    for suffix in ("", "/lines", "/report.csv"):
        assert_problem(b.get(f"{BATCHES}/{batch['id']}{suffix}"), 404, "batch_not_found")
    assert_problem(b.post(f"{BATCHES}/{batch['id']}/cancel", headers=headers_b), 404, "batch_not_found")
    assert b.get(BATCHES).json() == {"batches": []}
    # L'existant de acme ne sert jamais à l'aperçu de beta.
    other = preview(b, headers_b, "customers", CUSTOMERS, mode="update")
    assert other["counts"]["create"] == 3 and other["counts"]["update"] == 0
    assert a.get(f"{BATCHES}/{batch['id']}").json()["state"] == "ready"


def test_rights_module_and_session(world: World, hasher: PasswordService) -> None:
    activate(world)
    with Session(world.control) as db:
        role = db.query(RoleRow).filter(RoleRow.code == "vendeur").one()
        user = create_user(db, email="vendeur@exemple.cd", nom="v", password=GOOD_PASSWORD, hasher=hasher)
        db.add(Appartenance(utilisateur_id=user.id, entreprise_id=world.company_a, role_id=role.id))
        db.commit()
    app = build_app(world, import_batches.router)
    rows = [r for r in tenant_routes(app) if r.path.startswith("/api/v1/imports/")]
    assert len(rows) == 6 and all(set(r.permissions) == {"plateforme.import"} for r in rows)

    admin, admin_headers = client_of(world)
    batch = preview(admin, admin_headers, "articles", ARTICLES)["id"]
    reads = [BATCHES, f"{BATCHES}/{batch}", f"{BATCHES}/{batch}/lines", f"{BATCHES}/{batch}/report.csv"]
    anonymous = new_client(app)
    for path in reads:
        assert_problem(anonymous.get(path), 401, "session_required")
    for email in (NOBODY_A, READER_A):
        client, headers = client_of(world, email)
        for path in reads:
            assert_problem(client.get(path), 403, "permission_denied")
        assert_problem(send(client, headers, "articles", ARTICLES), 403, "permission_denied")
    assert_problem(admin.post(f"{BATCHES}/{batch}/cancel"), 403, "csrf_failed")
    assert_problem(admin.post(BATCHES, params={"template": "articles"}, files={"file": ("f.csv", ARTICLES)}), 403, "csrf_failed")

    seller, seller_headers = client_of(world, "vendeur@exemple.cd")  # import + ventes.view, pas stock.view
    assert preview(seller, seller_headers, "customers", CUSTOMERS)["counts"]["total"] == 3
    body = assert_problem(send(seller, seller_headers, "articles", ARTICLES), 403, "permission_denied")
    assert body["permission"] == "stock.view"
    for path in reads[1:]:
        assert_problem(seller.get(path), 403, "permission_denied")
    assert [x["template"] for x in seller.get(BATCHES).json()["batches"]] == ["customers"]

    activate(world, "ventes", company=world.company_a)
    admin, admin_headers = client_of(world)
    assert_problem(admin.get(f"{BATCHES}/{batch}"), 404, "template_not_found")
    assert_problem(send(admin, admin_headers, "articles", ARTICLES), 404, "template_not_found")

    set_company(world.control, world.company_a, statut="suspendue")
    world.runtime.invalidate(world.company_a)
    assert_problem(admin.get(BATCHES), 403, "company_suspended")


def test_file_content_never_reaches_the_logs(world: World, caplog: pytest.LogCaptureFixture) -> None:
    activate(world)
    client, headers = client_of(world)
    secret = "SENTINELLE-7391"
    data = csv_bytes(["Code article", "Désignation", "Colonne " + secret], [secret, secret, secret])
    with caplog.at_level(logging.DEBUG, logger="vorpal"):
        batch = preview(client, headers, "articles", data)
        lines(client, batch["id"])
        client.get(f"{BATCHES}/{batch['id']}/report.csv")
    assert secret not in caplog.text and secret not in "".join(str(r.__dict__) for r in caplog.records)
    with world.runtime.acquire(world.company_a) as tenant, tenant.engine.connect() as conn:
        audit = str(conn.execute(text("SELECT action, entite_id, apres FROM plateforme_audit")).all())
    assert "IMPORT_PREVIEW" in audit and secret not in audit


def test_storage_failure_leaves_nothing_and_logs_no_data(
    world: World, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    activate(world)
    client, headers = client_of(world)
    secret = "SENTINELLE-5523"
    real = staging._row
    # ``action`` à NULL : la base refuse l'insertion, et son message cite les paramètres.
    monkeypatch.setattr(staging, "_row", lambda batch, line: {**real(batch, line), "action": None})
    data = csv_bytes(["Code article", "Désignation"], [secret, secret])
    with caplog.at_level(logging.DEBUG, logger="vorpal"):
        assert_problem(send(client, headers, "articles", data), 503, "import_storage_failed")
    assert secret not in caplog.text
    assert client.get(BATCHES).json() == {"batches": []}


# -- volume ---------------------------------------------------------------------------------------
def xlsx_bytes(rows: list[list[str]]) -> bytes:
    from openpyxl import Workbook

    workbook = Workbook(write_only=True)
    sheet = workbook.create_sheet("Articles")
    for row in rows:
        sheet.append(row)
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


@pytest.mark.parametrize("kind", ["csv", "xlsx"])
def test_fifty_thousand_lines(world: World, kind: str) -> None:
    activate(world)
    seed(world, world.company_a)
    client, headers = client_of(world)
    rows = [["Code article", "Désignation", "Unité", "Devise", "Catégorie", "Seuil de réapprovisionnement"]]
    rows += [[f"V{i:05d}", f"Article {i}", "kg", "USD", "Divers", "1,5"] for i in range(49_999)]
    rows += [["A1", "Article Un bis", "", "", "", ""]]
    data = csv_bytes(*rows) if kind == "csv" else xlsx_bytes(rows)
    start = time.perf_counter()
    response = client.post(
        BATCHES, params={"template": "articles", "mode": "update"}, files={"file": (f"f.{kind}", data)}, headers=headers
    )
    created = time.perf_counter() - start
    assert response.status_code == 201, response.text
    batch = response.json()
    assert batch["counts"]["create"] == 49_999 and batch["counts"]["update"] == 1
    start = time.perf_counter()
    page = client.get(f"{BATCHES}/{batch['id']}/lines", params={"after": 49_900, "limit": 200}).json()
    paged = time.perf_counter() - start
    assert len(page["items"]) == 101 and page["next_after"] is None
    start = time.perf_counter()
    report = client.get(f"{BATCHES}/{batch['id']}/report.csv").content
    reported = time.perf_counter() - start
    assert report.count(b"\r\n") == 50_001
    start = time.perf_counter()
    client.post(f"{BATCHES}/{batch['id']}/cancel", headers=headers)
    cancelled = time.perf_counter() - start
    with world.runtime.acquire(world.company_a) as tenant:
        database = tenant.engine.dialect.name
    print(
        f"MESURE 50000 lignes {kind} ({len(data) / 1e6:.1f} Mo), base entreprise {database}, contrôle "
        f"{world.control.dialect.name} : aperçu {created:.1f} s, page {paged * 1000:.0f} ms, "
        f"rapport {reported:.1f} s, annulation {cancelled:.1f} s"
    )
