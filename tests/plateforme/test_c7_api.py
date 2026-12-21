"""Brique C7 : contrôle serveur de l'abonnement sur la VRAIE chaîne (sessions B4, gardes D2, runtime C3).

- suspendu / résilié : toutes les routes d'entreprise refusées, sessions de l'entreprise révoquées ;
- grâce : lecture seule sur TOUTES les routes d'écriture (table des routes, comme la matrice de D2) ;
- déconnexion, ``/me`` et changement de mot de passe restent permis ;
- isolation : suspendre acme ne touche pas beta, y compris pour un utilisateur membre des deux.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, timedelta
from typing import Annotated, Any

import pytest
from fastapi import APIRouter, Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.orm import Session

from tests.plateforme import api_world as aw
from tests.plateforme.api_helpers import assert_problem
from tests.plateforme.api_world import (
    ADMIN_A,
    ADMIN_B,
    MULTI,
    NEW_PASSWORD,
    World,
    build_app,
    csrf_headers,
    login,
    login_ok,
    new_client,
)
from tests.plateforme.conftest import GOOD_PASSWORD
from tests.plateforme.d6_world import OWNER_A, d6  # noqa: F401  (fixture)
from vorpal.plateforme.api.deps import Access, require_company, require_permission
from vorpal.plateforme.api.guards import RouteInfo, tenant_routes
from vorpal.plateforme.api.routes import subscription as subscription_routes
from vorpal.plateforme.control.models import Abonnement
from vorpal.plateforme.tenancy.subscription_service import SubscriptionService

box = aw.box
strategy = aw.strategy
world = aw.world

TODAY = date(2026, 11, 29)  # le jour de FakeClock
DUMMY = "10000000-0000-4000-8000-000000000001"
ME, LOGOUT, PASSWORD = "/api/v1/auth/me", "/api/v1/auth/logout", "/api/v1/auth/password"
SUBSCRIPTION = "/api/v1/subscription"
SAFE = {"GET", "HEAD", "OPTIONS"}


# -- outils ----------------------------------------------------------------------------------------------------
def put(world: World, entreprise_id: str, statut: str, due: date | None = None, grace: int = 7) -> None:
    with Session(world.control) as db:
        db.add(
            Abonnement(
                entreprise_id=entreprise_id, statut=statut, echeance_le=due, delai_grace_jours=grace
            )
        )
        db.commit()


def operator(world: World) -> SubscriptionService:
    """Le service d'exploitation, branché comme en production : le cache de l'API et le runtime sont invalidés."""
    return SubscriptionService(
        world.control,
        clock=world.clock,
        on_change=[world.services.subscription_gate.invalidate],
        on_company_status_change=[world.runtime.invalidate],
    )


def connect(app: FastAPI, email: str, **extra: Any) -> tuple[TestClient, str]:
    client = new_client(app)
    return client, login_ok(client, email, **extra)


def path_of(row: RouteInfo) -> str:
    path = row.path
    for name in row.path_params:
        path = path.replace("{" + name + "}", DUMMY)
    return path


def call(client: TestClient, row: RouteInfo, csrf: str) -> Any:
    kwargs: dict[str, Any] = {"headers": csrf_headers(csrf)}
    if row.method not in ("GET", "DELETE"):
        kwargs["json"] = {}
    return client.request(row.method, path_of(row), **kwargs)


FUTURE_GUARD = require_company()
FUTURE_PERMISSION = require_permission("ventes.create")


def future_router() -> APIRouter:
    """Routes d'un module futur : écrites avec les gardes habituelles, sans aucune connaissance de C7."""
    router = APIRouter(prefix="/futur", tags=["Futur"])

    def reply(_access: Access) -> dict[str, str]:
        return {"ok": "oui"}

    @router.get("/lire")
    def read(access: Annotated[Access, Depends(FUTURE_GUARD)]) -> dict[str, str]:
        return reply(access)

    @router.post("/ecrire")
    def write_post(access: Annotated[Access, Depends(FUTURE_GUARD)]) -> dict[str, str]:
        return reply(access)

    @router.put("/ecrire")
    def write_put(access: Annotated[Access, Depends(FUTURE_GUARD)]) -> dict[str, str]:
        return reply(access)

    @router.patch("/ecrire")
    def write_patch(access: Annotated[Access, Depends(FUTURE_GUARD)]) -> dict[str, str]:
        return reply(access)

    @router.delete("/ecrire")
    def write_delete(access: Annotated[Access, Depends(FUTURE_GUARD)]) -> dict[str, str]:
        return reply(access)

    @router.post("/avec-permission")
    def with_permission(
        access: Annotated[Access, Depends(FUTURE_PERMISSION)],
    ) -> dict[str, str]:
        return reply(access)

    return router


def app_with_everything(world: World) -> FastAPI:
    return build_app(world, future_router(), *_extra_routers(world))


def _extra_routers(world: World) -> list[APIRouter]:
    from vorpal.plateforme.api.modules.ventes import router as ventes_router
    from vorpal.plateforme.api.routes import company, navigation, users

    return [ventes_router, users.router, company.router, navigation.router, subscription_routes.router]


@contextmanager
def count_selects(world: World, table: str) -> Iterator[list[str]]:
    seen: list[str] = []

    def spy(_c: Any, _cur: Any, statement: str, *_a: Any) -> None:
        if statement.lstrip().upper().startswith("SELECT") and f"FROM {table}" in statement:
            seen.append(statement)

    event.listen(world.control, "before_cursor_execute", spy)
    try:
        yield seen
    finally:
        event.remove(world.control, "before_cursor_execute", spy)


# -- 1. comportement inchangé sans ligne d'abonnement --------------------------------------------------------------
def test_a_company_without_a_subscription_row_is_served_as_before(world: World) -> None:
    app = app_with_everything(world)
    client, csrf = connect(app, ADMIN_A)
    assert client.get("/api/v1/whoami").status_code == 200
    created = client.post("/api/v1/notes", json={"texte": "essai"}, headers=csrf_headers(csrf))
    assert created.status_code == 201


# -- 2. suspendu : coupure sur toutes les routes, immédiate dans le processus ---------------------------------------
def test_suspension_through_the_service_cuts_every_route_at_once_and_spares_the_other_company(
    world: World,
) -> None:
    app = app_with_everything(world)
    a, csrf_a = connect(app, ADMIN_A)
    b, csrf_b = connect(app, ADMIN_B)
    rows = tenant_routes(app)
    assert any(r.method == "POST" for r in rows) and any(r.method == "GET" for r in rows)
    operator(world).update(world.company_a, operateur="josh", motif="impayé", statut="suspendu")
    for index, row in enumerate(rows):  # session révoquée : refusée avant même l'entreprise
        # La première réponse efface le cookie (« session_expired ») ; les suivantes n'en ont plus.
        assert_problem(call(a, row, csrf_a), 401, "session_expired" if index == 0 else "session_required")
    assert b.get("/api/v1/whoami").status_code == 200  # beta n'a rien vu
    post = b.post("/api/v1/notes", json={"texte": "beta écrit"}, headers=csrf_headers(csrf_b))
    assert post.status_code == 201


def test_a_new_login_into_a_suspended_company_gets_a_session_that_serves_nothing(world: World) -> None:
    """Comportement EXISTANT, consigné : la connexion n'inspecte pas le statut ; toute route d'entreprise refuse."""
    app = app_with_everything(world)
    operator(world).update(world.company_a, operateur="josh", motif="impayé", statut="suspendu")
    client, _csrf = connect(app, ADMIN_A)
    for row in tenant_routes(app):
        assert_problem(call(client, row, _csrf), 403, "company_suspended")
    assert client.get(ME).status_code == 200  # /me reste lisible : l'écran peut expliquer la coupure
    assert client.get(ME).json()["abonnement"]["statut"] == "suspendu"


def test_effective_suspension_is_refused_even_before_the_status_is_materialized(world: World) -> None:
    """Échéance et grâce dépassées, rien d'écrit : la lecture est la vérité (aucune tâche planifiée requise)."""
    put(world, world.company_a, "actif", TODAY - timedelta(days=30))
    app = app_with_everything(world)
    client, csrf = connect(app, ADMIN_A)
    for row in tenant_routes(app):
        assert_problem(call(client, row, csrf), 403, "company_suspended")


def test_reactivation_restores_access_after_a_new_login(world: World) -> None:
    app = app_with_everything(world)
    s = operator(world)
    s.update(world.company_a, operateur="josh", motif="impayé", statut="suspendu")
    s.update(world.company_a, operateur="josh", motif="payé", statut="actif")
    client, _csrf = connect(app, ADMIN_A)
    assert client.get("/api/v1/whoami").status_code == 200


# -- 3. délai réel de la coupure sans le service (cache borné) ------------------------------------------------------
def test_a_change_made_by_another_process_takes_effect_within_the_cache_delay(world: World) -> None:
    put(world, world.company_a, "actif")
    app = app_with_everything(world)
    client, _csrf = connect(app, ADMIN_A)
    assert client.get("/api/v1/whoami").status_code == 200  # l'état est mis en cache
    with Session(world.control) as db:  # un autre processus (le script d'exploitation) coupe
        row = db.query(Abonnement).filter_by(entreprise_id=world.company_a).one()
        row.statut = "suspendu"
        db.commit()
    world.clock.advance(seconds=29)
    assert client.get("/api/v1/whoami").status_code == 200  # encore dans le délai de 30 s
    world.clock.advance(seconds=2)
    assert_problem(client.get("/api/v1/whoami"), 403, "company_suspended")


# -- 4. grâce : lecture seule sur TOUTES les routes d'écriture --------------------------------------------------------
def grace_world(world: World) -> FastAPI:
    put(world, world.company_a, "actif", TODAY - timedelta(days=2))  # échéance dépassée : grâce effective
    return app_with_everything(world)


def test_grace_refuses_every_unsafe_tenant_route_and_serves_every_safe_one(world: World) -> None:
    app = grace_world(world)
    client, csrf = connect(app, ADMIN_A)
    rows = tenant_routes(app)
    unsafe = [r for r in rows if r.method not in SAFE]
    safe = [r for r in rows if r.method in SAFE]
    assert len(unsafe) >= 10 and len(safe) >= 8  # ventes, utilisateurs, entreprise, essai, futur
    assert {"POST", "PUT", "PATCH", "DELETE"} <= {r.method for r in unsafe}
    for row in unsafe:
        body = assert_problem(call(client, row, csrf), 403, "subscription_read_only")
        assert body["code"] == "subscription_read_only", row.label
    for row in safe:
        response = call(client, row, csrf)
        code = response.json().get("code") if response.headers["content-type"].startswith("application/problem") else None
        assert code not in ("subscription_read_only", "company_suspended"), f"{row.label} : {response.text}"
        assert response.status_code < 500, row.label


def test_grace_write_is_refused_before_anything_is_written(world: World) -> None:
    app = grace_world(world)
    client, csrf = connect(app, ADMIN_A)
    denied = client.post("/api/v1/notes", json={"texte": "ne doit pas passer"}, headers=csrf_headers(csrf))
    assert_problem(denied, 403, "subscription_read_only")
    assert client.get("/api/v1/notes/note-a").json()["texte"] == aw.TEXT_A
    other, other_csrf = connect(app, ADMIN_B)
    assert other.post("/api/v1/notes", json={"texte": "beta"}, headers=csrf_headers(other_csrf)).status_code == 201


def test_a_future_write_route_is_covered_without_being_listed(world: World) -> None:
    app = grace_world(world)
    client, csrf = connect(app, ADMIN_A)
    assert client.get("/api/v1/futur/lire").status_code == 200
    for method in ("POST", "PUT", "PATCH", "DELETE"):
        assert_problem(
            client.request(method, "/api/v1/futur/ecrire", headers=csrf_headers(csrf)),
            403,
            "subscription_read_only",
        )
    assert_problem(
        client.post("/api/v1/futur/avec-permission", headers=csrf_headers(csrf)),
        403,
        "subscription_read_only",
    )


def test_logout_me_and_password_change_stay_allowed_in_grace(world: World) -> None:
    app = grace_world(world)
    me, _ = connect(app, ADMIN_A)
    body = me.get(ME).json()
    assert body["abonnement"] == {"statut": "grace", "lecture_seule": True, "rappel": None}
    pw, csrf = connect(app, ADMIN_A)
    changed = pw.post(
        PASSWORD,
        json={"current_password": GOOD_PASSWORD, "new_password": NEW_PASSWORD},
        headers=csrf_headers(csrf),
    )
    assert changed.status_code == 204
    assert login(new_client(app), ADMIN_A, NEW_PASSWORD).status_code == 200
    out, csrf_out = connect(app, ADMIN_A, password=NEW_PASSWORD)
    assert out.post(LOGOUT, headers=csrf_headers(csrf_out)).status_code == 204


def test_leaving_grace_restores_writes(world: World) -> None:
    app = grace_world(world)
    client, csrf = connect(app, ADMIN_A)
    assert_problem(
        client.post("/api/v1/notes", json={"texte": "x"}, headers=csrf_headers(csrf)),
        403,
        "subscription_read_only",
    )
    operator(world).update(
        world.company_a, operateur="josh", motif="renouvelé", statut="actif", echeance=TODAY + timedelta(days=30)
    )
    assert client.post("/api/v1/notes", json={"texte": "x"}, headers=csrf_headers(csrf)).status_code == 201


# -- 5. isolation : utilisateur membre des deux entreprises ------------------------------------------------------------
def test_suspending_acme_revokes_only_the_acme_session_of_a_member_of_both(world: World) -> None:
    app = app_with_everything(world)
    in_a, _ = connect(app, MULTI, entreprise="acme")
    in_b, csrf_b = connect(app, MULTI, entreprise="beta")
    assert in_a.get("/api/v1/whoami").status_code == 200 and in_b.get("/api/v1/whoami").status_code == 200
    operator(world).update(world.company_a, operateur="josh", motif="impayé", statut="suspendu")
    assert_problem(in_a.get("/api/v1/whoami"), 401, "session_expired")
    assert in_b.get("/api/v1/whoami").json()["slug"] == "beta"
    assert in_b.post("/api/v1/notes", json={"texte": "toujours là"}, headers=csrf_headers(csrf_b)).status_code in (201, 403)


def test_grace_of_acme_does_not_make_beta_read_only(world: World) -> None:
    app = grace_world(world)
    b, csrf_b = connect(app, ADMIN_B)
    assert b.post("/api/v1/notes", json={"texte": "ok"}, headers=csrf_headers(csrf_b)).status_code == 201


# -- 6. lecture côté entreprise ---------------------------------------------------------------------------------------------
def test_owner_reads_the_subscription_without_any_price(world: World, d6: Any) -> None:  # noqa: F811
    put(world, world.company_a, "actif", TODAY + timedelta(days=12))
    app = app_with_everything(world)
    client, _ = connect(app, OWNER_A)
    body = client.get(SUBSCRIPTION).json()
    assert body == {
        "statut": "actif",
        "statut_stocke": "actif",
        "echeance_le": str(TODAY + timedelta(days=12)),
        "jours_restants": 12,
        "delai_grace_jours": 7,
        "grace_fin_le": None,
        "rappel": 15,
        "lecture_seule": False,
        "acces": True,
        "suivi_enregistre": True,
    }
    assert not any(word in str(body).lower() for word in ("prix", "price", "tarif", "montant", "amount"))


def test_subscription_route_requires_the_permission_and_is_company_scoped(world: World, d6: Any) -> None:  # noqa: F811
    put(world, world.company_a, "essai", TODAY + timedelta(days=3))
    app = app_with_everything(world)
    admin, _ = connect(app, ADMIN_A)  # l'administrateur n'a PAS plateforme.subscription (annexe A)
    assert_problem(admin.get(SUBSCRIPTION), 403, "permission_denied")
    anonymous = new_client(app)
    assert_problem(anonymous.get(SUBSCRIPTION), 401, "session_required")
    owner, _ = connect(app, OWNER_A)
    assert owner.get(SUBSCRIPTION).json()["rappel"] == 7  # l'entreprise est celle de la session (R5)


def test_subscription_route_for_a_company_without_a_row_reports_the_implicit_state(
    world: World, d6: Any  # noqa: F811
) -> None:
    app = app_with_everything(world)
    owner, _ = connect(app, OWNER_A)
    body = owner.get(SUBSCRIPTION).json()
    assert (body["statut"], body["acces"], body["suivi_enregistre"], body["echeance_le"]) == ("actif", True, False, None)


def test_me_carries_a_minimal_notice_for_every_member(world: World) -> None:
    put(world, world.company_a, "actif", TODAY + timedelta(days=5))
    app = app_with_everything(world)
    client, _ = connect(app, ADMIN_A)
    assert client.get(ME).json()["abonnement"] == {"statut": "actif", "lecture_seule": False, "rappel": 7}
    none_row, _ = connect(app, ADMIN_B)
    assert none_row.get(ME).json()["abonnement"] == {"statut": "actif", "lecture_seule": False, "rappel": None}


# -- 7. coût d'une requête de contrôle supplémentaire ------------------------------------------------------------------------
def test_the_subscription_read_is_cached_and_bounded(world: World) -> None:
    put(world, world.company_a, "actif", TODAY + timedelta(days=90))
    app = app_with_everything(world)
    client, _ = connect(app, ADMIN_A)
    with count_selects(world, "abonnements") as seen:
        for _ in range(60):
            assert client.get("/api/v1/whoami").status_code == 200
    assert len(seen) <= 2, f"{len(seen)} lectures d'abonnement pour 60 requêtes (cache de 30 s attendu)"
    world.clock.advance(seconds=31)
    with count_selects(world, "abonnements") as seen:
        client.get("/api/v1/whoami")
        client.get("/api/v1/whoami")
    assert len(seen) == 1  # une relecture après l'expiration, puis le cache


def test_an_unreadable_subscription_table_fails_closed(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    app = app_with_everything(world)
    client, _ = connect(app, ADMIN_A)

    def broken(*_a: object, **_k: object) -> None:
        raise RuntimeError("base de contrôle indisponible")

    monkeypatch.setattr(world.services.subscription_gate, "state", broken)
    response = client.get("/api/v1/whoami")
    assert response.status_code >= 500  # jamais de passage « ouvert par erreur »
