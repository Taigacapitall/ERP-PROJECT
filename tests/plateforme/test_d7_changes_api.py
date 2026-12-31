"""Brique D7 : route ``GET /api/v1/changes``, refus d'une base en retard, migration des entreprises.

Monde de test D2 (``api_world``) : deux entreprises (SQLite), le module Ventes réel activé pour elles
(``activate_sales`` de D3) et le suivi des changements posé comme le fait le provisionnement ou
``scripts/d7_migrate_tenants.py``. Les droits viennent des rôles réels (administrateur, lecteur, sans droit).
"""

from __future__ import annotations

import secrets
import threading
from collections.abc import Callable
from datetime import timedelta
from typing import Any, cast

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.engine import Engine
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
    login_ok,
    new_client,
)
from tests.plateforme.d3_world import activate_sales
from tests.plateforme.test_runtime import RecordingStrategy
from tests.ventes.d3_world import ALL
from tests.ventes.d3_world import World as VentesWorld
from vorpal.core import User
from vorpal.modules.ventes.module import VentesModule
from vorpal.plateforme.audit.changes import compact_changes, install_change_tracking
from vorpal.plateforme.audit.schema import LATEST_TENANT_VERSION, apply_schema
from vorpal.plateforme.control.models import Entreprise
from vorpal.plateforme.security.secrets import SecretBox
from vorpal.plateforme.tenancy.changes_ops import (
    TenantRef,
    compact_tenants,
    exit_code,
    migrate_tenants,
    scrub,
)
from vorpal.plateforme.tenancy.runtime import TenantUnavailableError, credentials_context

# Fixtures (rattachées par nom : pytest les trouve dans ce module).
box = aw.box
strategy = aw.strategy
world = aw.world

FEED = "/api/v1/changes"
ACTOR = User(id="U1", username="josh", direct_permissions=ALL)
FUTURE = timedelta(days=3650)


# -- préparation ------------------------------------------------------------------------------------------------
def prepare(world: World, *, track: bool = True) -> None:
    """Active Ventes pour acme et beta, démarre leur contexte et (par défaut) pose le suivi."""
    activate_sales(world)
    for company in (world.company_a, world.company_b):
        with world.runtime.acquire(company) as tenant:  # démarre Ventes : ses tables existent
            if track:
                install_change_tracking(tenant.engine)


def sales(world: World, company: str) -> Any:
    """Un monde de test Ventes branché sur le contexte réel de l'entreprise (mêmes services, même base)."""
    with world.runtime.acquire(company) as tenant:
        module = cast(VentesModule, tenant.modules["ventes"])
        return VentesWorld(module, tenant.engine, ACTOR, tenant.engine.dialect.name)


def client_of(app: FastAPI, email: str) -> TestClient:
    client = new_client(app)
    login_ok(client, email)
    return client


def walk(client: TestClient, *, since: str | None = None, limit: int = 50) -> tuple[list[dict[str, Any]], str]:
    """Suit le flux jusqu'à la fin : (entrées, dernier curseur)."""
    items: list[dict[str, Any]] = []
    cursor = since
    while True:
        params: dict[str, Any] = {"limit": limit}
        if cursor is not None:
            params["since"] = cursor
        response = client.get(FEED, params=params)
        assert response.status_code == 200, response.text
        body = response.json()
        items.extend(body["items"])
        cursor = body["next_cursor"]
        if not body["has_more"]:
            return items, str(cursor)


# -- la route -----------------------------------------------------------------------------------------------------
class TestFeedRoute:
    def test_a_session_is_required(self, world: World) -> None:
        prepare(world)
        assert new_client(build_app(world)).get(FEED).status_code == 401

    def test_changes_are_listed_with_the_documented_contract(self, world: World) -> None:
        prepare(world)
        customer = sales(world, world.company_a).customer("Acme")
        client = client_of(build_app(world), ADMIN_A)
        response = client.get(FEED)
        assert response.status_code == 200
        body = response.json()
        assert set(body) == {"items", "next_cursor", "has_more"} and body["has_more"] is False
        entry = next(i for i in body["items"] if i["id"] == customer)
        assert set(entry) == {
            "seq", "entity_type", "id", "op", "version", "updated_at", "deleted_at", "href",
        }
        assert entry["entity_type"] == "customer" and entry["op"] == "upsert" and entry["version"] >= 1
        assert entry["deleted_at"] is None and isinstance(entry["seq"], int)
        assert entry["href"] == f"/api/v1/customers/{customer}"
        assert entry["updated_at"].endswith("Z") or "+00:00" in entry["updated_at"]

    def test_the_href_of_every_type_is_a_readable_d5_route(self, world: World) -> None:
        """Chaque type publié a une route de lecture D5 (customer, payment, invoice, quote, order)."""
        from vorpal.plateforme.audit.changes import load_entities

        assert {e.read_path.split("/")[1] for e in load_entities()} == {
            "customers", "payments", "invoices", "quotes", "orders", "purchases",
        }

    def test_pagination_and_resume_after_interruption(self, world: World) -> None:
        prepare(world)
        sw = sales(world, world.company_a)
        ids = [sw.customer(f"C{n}") for n in range(5)]
        client = client_of(build_app(world), ADMIN_A)
        first = client.get(FEED, params={"limit": 2}).json()
        assert first["has_more"] is True and len(first["items"]) == 2
        more_ids = [sw.customer(f"D{n}") for n in range(2)]  # arrivent pendant que le client est coupé
        rest, cursor = walk(client, since=first["next_cursor"])
        seen = [i["id"] for i in (*first["items"], *rest) if i["entity_type"] == "customer"]
        assert seen == [*ids, *more_ids]
        assert walk(client, since=cursor)[0] == []  # client à jour : plus rien
        new_id = sw.customer("Tard")
        later, _ = walk(client, since=cursor)
        assert [i["id"] for i in later] == [new_id]

    def test_without_since_the_whole_state_is_replayed(self, world: World) -> None:
        prepare(world)
        sw = sales(world, world.company_a)
        ids = {sw.customer(f"C{n}") for n in range(3)}
        items, _ = walk(client_of(build_app(world), ADMIN_A))
        assert ids <= {i["id"] for i in items}

    def test_deletions_are_reported(self, world: World) -> None:
        prepare(world)
        sw = sales(world, world.company_a)
        invoice = sw.draft(sw.customer())
        sw.inv.delete_draft(ACTOR, invoice)
        items, _ = walk(client_of(build_app(world), ADMIN_A))
        last = [i for i in items if i["id"] == invoice][-1]
        assert last["op"] == "delete" and last["deleted_at"] is not None

    def test_limit_is_validated(self, world: World) -> None:
        prepare(world)
        client = client_of(build_app(world), ADMIN_A)
        for bad in (0, -1, 100000):
            assert client.get(FEED, params={"limit": bad}).status_code == 422

    def test_a_forged_or_garbage_cursor_is_refused(self, world: World) -> None:
        prepare(world)
        client = client_of(build_app(world), ADMIN_A)
        for bad in ("garbage", "a.b", "x" * 100):
            assert_problem(client.get(FEED, params={"since": bad}), 400, "invalid_cursor")

    def test_a_tampered_cursor_is_refused(self, world: World) -> None:
        prepare(world)
        sales(world, world.company_a).customer()
        client = client_of(build_app(world), ADMIN_A)
        cursor = client.get(FEED).json()["next_cursor"]
        tampered = cursor[:-2] + ("AA" if not cursor.endswith("AA") else "BB")
        assert_problem(client.get(FEED, params={"since": tampered}), 400, "invalid_cursor")


# -- 8, 9, 10 : permissions, module désactivé, isolation ------------------------------------------------------
class TestAccess:
    def test_a_user_without_permission_cannot_read_the_feed(self, world: World) -> None:
        prepare(world)
        sales(world, world.company_a).customer("Secret")
        client = client_of(build_app(world), NOBODY_A)
        body = assert_problem(client.get(FEED), 403, "permission_denied")
        assert "Secret" not in str(body)

    def test_a_reader_can_read_the_feed(self, world: World) -> None:
        prepare(world)
        customer = sales(world, world.company_a).customer()
        items, _ = walk(client_of(build_app(world), READER_A))
        assert customer in {i["id"] for i in items}

    def test_a_disabled_module_discloses_no_entry(self, world: World) -> None:
        prepare(world)
        sales(world, world.company_b).customer("Confidentiel")
        app = build_app(world)
        client = client_of(app, ADMIN_B)
        assert walk(client)[0] != []
        with Session(world.control) as db:
            company = db.get(Entreprise, world.company_b)
            assert company is not None
            company.modules_actifs = []
            db.commit()
        world.runtime.invalidate(world.company_b)
        body = client.get(FEED).json()
        assert body["items"] == [] and body["has_more"] is False
        assert "Confidentiel" not in client.get(FEED).text

    def test_two_companies_never_see_each_others_changes(self, world: World) -> None:
        prepare(world)
        only_a = sales(world, world.company_a).customer("A")
        only_b = sales(world, world.company_b).customer("B")
        app = build_app(world)
        ids_a = {i["id"] for i in walk(client_of(app, ADMIN_A))[0]}
        ids_b = {i["id"] for i in walk(client_of(app, ADMIN_B))[0]}
        assert only_a in ids_a and only_b not in ids_a
        assert only_b in ids_b and only_a not in ids_b

    def test_a_cursor_of_another_company_is_refused(self, world: World) -> None:
        prepare(world)
        sales(world, world.company_a).customer()
        app = build_app(world)
        cursor_a = client_of(app, ADMIN_A).get(FEED).json()["next_cursor"]
        assert_problem(client_of(app, ADMIN_B).get(FEED, params={"since": cursor_a}), 400, "invalid_cursor")

    def test_tracking_missing_for_an_active_module_fails_explicitly(self, world: World) -> None:
        prepare(world, track=False)
        client = client_of(build_app(world), ADMIN_A)
        assert_problem(client.get(FEED), 503, "changes_not_ready")


# -- 13, 14 : expiration et périmètre ---------------------------------------------------------------------------
class TestCursorLifecycle:
    def _engine(self, world: World, company: str) -> Engine:
        with world.runtime.acquire(company) as tenant:
            return tenant.engine

    def test_a_cursor_older_than_a_purged_tombstone_is_expired(self, world: World) -> None:
        prepare(world)
        sw = sales(world, world.company_a)
        customer = sw.customer()
        client = client_of(build_app(world), ADMIN_A)
        _, old_cursor = walk(client)
        invoice = sw.draft(customer)
        sw.inv.delete_draft(ACTOR, invoice)
        compact_changes(self._engine(world, world.company_a), retention=timedelta(days=90), now=_future())
        body = assert_problem(client.get(FEED, params={"since": old_cursor}), 410, "cursor_expired")
        assert body["reason"] == "horizon" and body["action"] == "full_resync"
        items, fresh = walk(client)  # synchronisation complète : repart de zéro
        assert invoice not in {i["id"] for i in items} and customer in {i["id"] for i in items}
        assert client.get(FEED, params={"since": fresh}).status_code == 200

    def test_a_full_resync_with_small_pages_completes_after_a_purge(self, world: World) -> None:
        """Régression : le curseur d'une resynchronisation (seq anciens < horizon) ne doit pas être refusé."""
        prepare(world)
        sw = sales(world, world.company_a)
        ids = [sw.customer(f"C{n}") for n in range(4)]
        invoice = sw.draft(sw.customer())
        sw.inv.delete_draft(ACTOR, invoice)
        compact_changes(self._engine(world, world.company_a), retention=timedelta(days=90), now=_future())
        items, _ = walk(client_of(build_app(world), ADMIN_A), limit=1)
        assert set(ids) <= {i["id"] for i in items} and invoice not in {i["id"] for i in items}

    def test_a_purge_in_the_middle_of_a_resync_expires_it(self, world: World) -> None:
        prepare(world)
        sw = sales(world, world.company_a)
        for n in range(3):
            sw.customer(f"C{n}")
        client = client_of(build_app(world), ADMIN_A)
        first = client.get(FEED, params={"limit": 1}).json()
        invoice = sw.draft(sw.customer())
        sw.inv.delete_draft(ACTOR, invoice)
        compact_changes(self._engine(world, world.company_a), retention=timedelta(days=90), now=_future())
        body = assert_problem(
            client.get(FEED, params={"since": first["next_cursor"], "limit": 1}), 410, "cursor_expired"
        )
        assert body["reason"] == "horizon"

    def test_compacting_intermediate_entries_does_not_expire_a_cursor(self, world: World) -> None:
        prepare(world)
        sw = sales(world, world.company_a)
        customer = sw.customer("v1")
        client = client_of(build_app(world), ADMIN_A)
        _, cursor = walk(client)
        sw.cs.update_customer(ACTOR, customer, name="v2")
        sw.cs.update_customer(ACTOR, customer, name="v3")
        compact_changes(self._engine(world, world.company_a), retention=timedelta(days=90))
        items, _ = walk(client, since=cursor)
        assert [i["id"] for i in items] == [customer]

    def test_a_change_of_visible_scope_invalidates_the_cursor(self, world: World) -> None:
        prepare(world)
        sales(world, world.company_b).customer()
        client = client_of(build_app(world), ADMIN_B)
        _, cursor = walk(client)
        with Session(world.control) as db:  # le module Ventes est désactivé : le périmètre visible change
            company = db.get(Entreprise, world.company_b)
            assert company is not None
            company.modules_actifs = []
            db.commit()
        world.runtime.invalidate(world.company_b)
        body = assert_problem(client.get(FEED, params={"since": cursor}), 410, "cursor_expired")
        assert body["reason"] == "scope_changed" and body["action"] == "full_resync"

    def test_scope_fingerprint_depends_on_the_visible_types(self) -> None:
        from vorpal.plateforme.api.changes import _scope_fingerprint

        assert _scope_fingerprint(["customer", "invoice"]) == _scope_fingerprint(["invoice", "customer"])
        assert _scope_fingerprint(["customer"]) != _scope_fingerprint(["customer", "invoice"])
        assert _scope_fingerprint([]) != _scope_fingerprint(["customer"])

    def test_a_cursor_ahead_of_the_journal_is_expired(self, world: World) -> None:
        """Base restaurée à un état plus ancien : le curseur du client est en avance."""
        prepare(world)
        sw = sales(world, world.company_a)
        client = client_of(build_app(world), ADMIN_A)
        for n in range(3):
            sw.customer(f"C{n}")
        _, cursor = walk(client)
        engine = self._engine(world, world.company_a)
        with engine.begin() as conn:  # simulation : tête du journal ramenée en arrière
            conn.execute(text("UPDATE plateforme_changes_tete SET seq = 0"))
        body = assert_problem(client.get(FEED, params={"since": cursor}), 410, "cursor_expired")
        assert body["reason"] == "ahead"


def _future() -> Any:
    from datetime import UTC, datetime

    return datetime.now(UTC) + FUTURE


# -- refus d'une base en retard + migration des bases existantes ---------------------------------------------------
def add_outdated_company(control: Engine, strategy: RecordingStrategy, box: SecretBox, slug: str) -> str:
    """Entreprise provisionnée AVANT D7 : schéma Plateforme en version 1, sans journal des changements."""
    name, password = f"vorpal_{slug}", secrets.token_urlsafe(16)
    strategy.ensure_role(name, password)
    strategy.ensure_database(name, name)
    engine = strategy.connect(name, password)
    try:
        apply_schema(engine)
        with engine.begin() as conn:
            for table in (
                "plateforme_changes_suivi", "plateforme_changes_compactage",
                "plateforme_changes", "plateforme_changes_tete",
            ):
                conn.execute(text(f"DROP TABLE {table}"))
            conn.execute(
                text("UPDATE vorpal_schema_versions SET version = 1 WHERE module_name = 'plateforme'")
            )
    finally:
        engine.dispose()
    with Session(control) as db:
        company = Entreprise(
            slug=slug, nom=slug, statut="active", nom_base=name,
            etat_provisionnement="termine", modules_actifs=[],
        )
        db.add(company)
        db.flush()
        company.identifiants_chiffres = box.encrypt(password, credentials_context(company.id))
        db.commit()
        return company.id


def opener(strategy: RecordingStrategy, box: SecretBox, boom: set[str] | None = None) -> Callable[[TenantRef], Engine]:
    def open_engine(ref: TenantRef) -> Engine:
        if boom and ref.slug in boom:
            raise RuntimeError("connexion impossible password=hunter2 postgresql://u:hunter2@h/db")
        assert ref.nom_base is not None and ref.token is not None
        password = box.decrypt_text(ref.token, credentials_context(ref.entreprise_id))
        return strategy.connect(ref.nom_base, password)

    return open_engine


def version_of(strategy: RecordingStrategy, box: SecretBox, world: World, slug: str) -> int:
    from vorpal.plateforme.tenancy.changes_ops import _version, list_tenants

    ref = next(r for r in list_tenants(world.control) if r.slug == slug)
    engine = opener(strategy, box)(ref)
    try:
        return _version(engine)
    finally:
        engine.dispose()


class TestOutdatedTenant:
    def test_the_runtime_refuses_an_outdated_tenant_without_migrating_it(
        self, world: World, strategy: RecordingStrategy, box: SecretBox
    ) -> None:
        old = add_outdated_company(world.control, strategy, box, "ancienne")
        with pytest.raises(TenantUnavailableError) as info, world.runtime.acquire(old):
            pass
        assert info.value.code == "tenant_schema_outdated"
        assert "d7_migrate_tenants" in str(info.value)
        assert version_of(strategy, box, world, "ancienne") == 1  # aucune migration implicite


def _refs(world: World) -> list[TenantRef]:
    from vorpal.plateforme.tenancy.changes_ops import list_tenants

    return list_tenants(world.control)


class TestMigrationOps:
    def test_dry_run_reports_without_changing_anything(
        self, world: World, strategy: RecordingStrategy, box: SecretBox
    ) -> None:
        add_outdated_company(world.control, strategy, box, "ancienne")
        reports = migrate_tenants(world.control, opener(strategy, box), only=["ancienne"], dry_run=True)
        assert [(r.slug, r.outcome, r.version_before) for r in reports] == [("ancienne", "would_migrate", 1)]
        assert version_of(strategy, box, world, "ancienne") == 1

    def test_migration_brings_the_tenant_to_the_latest_schema_then_is_idempotent(
        self, world: World, strategy: RecordingStrategy, box: SecretBox
    ) -> None:
        old = add_outdated_company(world.control, strategy, box, "ancienne")
        first = migrate_tenants(world.control, opener(strategy, box), only=["ancienne"])
        assert first[0].outcome == "migrated"
        assert (first[0].version_before, first[0].version_after) == (1, LATEST_TENANT_VERSION)
        assert exit_code(first) == 0
        with world.runtime.acquire(old):  # le runtime l'accepte maintenant
            pass
        second = migrate_tenants(world.control, opener(strategy, box), only=["ancienne"])
        assert second[0].outcome == "already_current"

    def test_a_failing_tenant_is_reported_and_the_others_continue(
        self, world: World, strategy: RecordingStrategy, box: SecretBox
    ) -> None:
        add_outdated_company(world.control, strategy, box, "casse")
        add_outdated_company(world.control, strategy, box, "saine")
        reports = migrate_tenants(world.control, opener(strategy, box, boom={"casse"}), only=["casse", "saine"])
        by_slug = {r.slug: r for r in reports}
        assert by_slug["casse"].outcome == "failed" and by_slug["saine"].outcome == "migrated"
        assert exit_code(reports) == 1
        assert "hunter2" not in by_slug["casse"].detail  # aucun mot de passe dans le rapport
        again = migrate_tenants(world.control, opener(strategy, box), only=["casse", "saine"])  # reprise
        assert {r.slug: r.outcome for r in again} == {"casse": "migrated", "saine": "already_current"}

    def test_an_unknown_slug_is_a_failure(self, world: World, strategy: RecordingStrategy, box: SecretBox) -> None:
        reports = migrate_tenants(world.control, opener(strategy, box), only=["inexistante"])
        assert reports[0].outcome == "failed" and exit_code(reports) == 1

    def test_tenants_not_fully_provisioned_are_skipped(self) -> None:
        from vorpal.plateforme.tenancy.changes_ops import _usable

        assert _usable(TenantRef("1", "x", "db", "tok", "en_cours")) is not None
        assert _usable(TenantRef("1", "x", None, None, "termine")) is not None
        assert _usable(TenantRef("1", "x", "db", "tok", "termine")) is None

    def test_two_concurrent_runs_end_in_the_same_state(
        self, world: World, strategy: RecordingStrategy, box: SecretBox
    ) -> None:
        add_outdated_company(world.control, strategy, box, "ancienne")
        results: list[list[Any]] = []
        errors: list[BaseException] = []

        def run() -> None:
            try:
                results.append(migrate_tenants(world.control, opener(strategy, box), only=["ancienne"]))
            except BaseException as exc:
                errors.append(exc)

        threads = [threading.Thread(target=run) for _ in range(3)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        assert not errors
        outcomes = [r[0].outcome for r in results]
        assert all(o in ("migrated", "already_current") for o in outcomes), outcomes
        assert version_of(strategy, box, world, "ancienne") == LATEST_TENANT_VERSION

    def test_compaction_skips_outdated_tenants_and_compacts_current_ones(
        self, world: World, strategy: RecordingStrategy, box: SecretBox
    ) -> None:
        add_outdated_company(world.control, strategy, box, "ancienne")
        skipped = compact_tenants(world.control, opener(strategy, box), retention=timedelta(days=90), only=["ancienne"])
        assert skipped[0].outcome == "skipped"
        migrate_tenants(world.control, opener(strategy, box), only=["ancienne"])
        done = compact_tenants(world.control, opener(strategy, box), retention=timedelta(days=90), only=["ancienne"])
        assert done[0].outcome == "compacted" and exit_code(done) == 0
        dry = compact_tenants(world.control, opener(strategy, box), retention=timedelta(days=90), only=["ancienne"], dry_run=True)
        assert dry[0].outcome == "would_compact"

    def test_error_messages_never_carry_credentials(self) -> None:
        cleaned = scrub("connexion à postgresql://role:s3cr3t@host/db échouée, password=s3cr3t")
        assert "s3cr3t" not in cleaned
