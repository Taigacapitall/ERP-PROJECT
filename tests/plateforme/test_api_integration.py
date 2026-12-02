"""Brique D1 : l'API branchée sur la vraie chaîne C2 + C3 (TenantRuntime), base de contrôle réelle.

Une route d'essai ouvre le contexte d'une entreprise comme le fera D2 (dans D2, l'identifiant viendra
de la session et non du chemin : ici il sert seulement à provoquer chaque erreur réelle de C3).
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi import APIRouter
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine

from tests.plateforme.api_helpers import assert_problem
from tests.plateforme.conftest import FakeClock
from tests.plateforme.test_runtime import (
    RecordingStrategy,
    add_light_company,
    make_runtime,
    set_company,
)
from vorpal.plateforme.api.app import create_app
from vorpal.plateforme.api.health import control_database_check
from vorpal.plateforme.security.secrets import KeyRing, SecretBox, generate_master_key
from vorpal.plateforme.settings import ApiSettings
from vorpal.plateforme.tenancy.runtime import TenantRuntime


@pytest.fixture
def box() -> SecretBox:
    return SecretBox(KeyRing.from_entries([generate_master_key("k1")]))


@pytest.fixture
def strategy(tmp_path: Path) -> RecordingStrategy:
    return RecordingStrategy(tmp_path)


def build(runtime: TenantRuntime, control: Engine) -> TestClient:
    router = APIRouter()

    @router.get("/tenant/{entreprise_id}")
    def tenant_info(entreprise_id: str) -> dict[str, object]:
        with runtime.acquire(entreprise_id) as tenant:
            return {"slug": tenant.slug, "audit_ok": tenant.audit.verify_chain()}

    app = create_app(
        ApiSettings(),
        readiness=[control_database_check(control)],
        routers=[router],
        shutdown_hooks=[runtime.close],  # ordre d'arrêt : le runtime libère ses moteurs
    )
    return TestClient(app, raise_server_exceptions=False)


def test_real_tenant_errors_become_stable_problems(
    migrated: Engine, strategy: RecordingStrategy, box: SecretBox, clock: FakeClock
) -> None:
    runtime = make_runtime(migrated, strategy, box, clock)
    active = add_light_company(migrated, strategy, box, "acme")
    suspended = add_light_company(migrated, strategy, box, "gel")
    archived = add_light_company(migrated, strategy, box, "old")
    waiting = add_light_company(migrated, strategy, box, "wait")
    broken = add_light_company(migrated, strategy, box, "inach")
    set_company(migrated, suspended, statut="suspendue")
    set_company(migrated, archived, statut="archivee")
    set_company(migrated, waiting, statut="en_attente_validation")
    set_company(migrated, broken, etat_provisionnement="echec")
    client = build(runtime, migrated)

    ok = client.get(f"/api/v1/tenant/{active}")
    assert ok.status_code == 200 and ok.json() == {"slug": "acme", "audit_ok": True}
    assert_problem(client.get(f"/api/v1/tenant/{suspended}"), 403, "company_suspended")
    assert_problem(client.get(f"/api/v1/tenant/{archived}"), 403, "company_archived")
    assert_problem(client.get(f"/api/v1/tenant/{waiting}"), 403, "company_not_active")
    assert_problem(client.get(f"/api/v1/tenant/{broken}"), 503, "company_not_provisioned")
    assert_problem(client.get("/api/v1/tenant/inconnue"), 404, "company_not_found")
    assert_problem(client.get("/api/v1/tenant/%20"), 422, "invalid_company")

    # Réactivation : prise en compte sans redémarrage (C3 relit le statut), même format de succès.
    set_company(migrated, suspended, statut="active")
    runtime.invalidate(suspended)
    assert client.get(f"/api/v1/tenant/{suspended}").status_code == 200
    runtime.close()


def test_closed_runtime_is_a_503_and_shutdown_releases_every_engine(
    migrated: Engine, strategy: RecordingStrategy, box: SecretBox, clock: FakeClock
) -> None:
    runtime = make_runtime(migrated, strategy, box, clock)
    company = add_light_company(migrated, strategy, box, "acme")
    app = build(runtime, migrated).app
    with TestClient(app, raise_server_exceptions=False) as client:
        assert client.get("/readyz").json()["checks"] == {"control_database": "ok"}
        assert client.get(f"/api/v1/tenant/{company}").status_code == 200
        assert strategy.alive() == 1
    # Sortie du serveur : la fonction de fermeture a libéré le moteur de l'entreprise (C3).
    assert strategy.alive() == 0
    after = TestClient(app, raise_server_exceptions=False).get(f"/api/v1/tenant/{company}")
    assert_problem(after, 503, "runtime_closed")
    assert "runtime" not in after.json()["detail"].lower()  # détail générique des 5xx
