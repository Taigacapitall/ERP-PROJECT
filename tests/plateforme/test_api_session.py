"""Brique D2 : session par cookie, CSRF, entreprise issue de la session, droits, cycle de vie.

Chaîne réelle : base de contrôle migrée (SQLite, PostgreSQL si ``VORPAL_TEST_DATABASE_URL``), B3/B4/B6,
``TenantRuntime`` (C3) sur deux entreprises, application D1 composée par ``create_secured_app``.
"""

from __future__ import annotations

from sqlalchemy import update
from sqlalchemy.orm import Session

from tests.plateforme import api_world as aw
from tests.plateforme.api_helpers import assert_problem
from tests.plateforme.api_world import (
    ADMIN_A,
    ADMIN_B,
    ME,
    MULTI,
    NEW_PASSWORD,
    NOBODY_A,
    NOTE_A,
    NOTE_B,
    READER_A,
    TEMP,
    TEXT_A,
    TEXT_B,
    World,
    build_app,
    csrf_headers,
    login,
    login_ok,
    new_client,
)
from tests.plateforme.conftest import GOOD_PASSWORD
from tests.plateforme.test_runtime import set_company
from vorpal.plateforme.control.models import Appartenance
from vorpal.plateforme.security.sessions import COOKIE_NAME

# Fixtures de api_world (rattachées par nom : pytest les trouve dans ce module).
box = aw.box
strategy = aw.strategy
world = aw.world


# -- connexion ------------------------------------------------------------------------------------------
def test_login_sets_a_secure_cookie_and_never_returns_the_session_token(world: World) -> None:
    client = new_client(build_app(world))
    response = login(client, ADMIN_A)
    assert response.status_code == 200, response.text
    cookie = response.headers["set-cookie"]
    assert cookie.startswith(f"{COOKIE_NAME}=")
    for attribute in ("Secure", "HttpOnly", "SameSite=Lax", "Path=/"):
        assert attribute in cookie
    assert "Domain" not in cookie
    token = client.cookies.get(COOKIE_NAME)
    assert token and token not in response.text
    body = response.json()
    assert body["entreprise"]["slug"] == "acme" and body["utilisateur"]["email"] == ADMIN_A
    assert body["must_change_password"] is False
    assert response.headers["cache-control"] == "no-store"


def test_me_gives_company_role_and_permissions_from_the_session(world: World) -> None:
    client = new_client(build_app(world))
    csrf = login_ok(client, READER_A)
    me = client.get(ME).json()
    assert me["entreprise"]["slug"] == "acme" and me["role"] == "lecteur"
    assert "ventes.view" in me["permissions"] and "ventes.create" not in me["permissions"]
    assert me["csrf_token"] == csrf
    assert [c["slug"] for c in me["entreprises"]] == ["acme"]


def test_bad_credentials_are_uniform(world: World) -> None:
    client = new_client(build_app(world))
    wrong = assert_problem(login(client, ADMIN_A, "mauvais-mot-de-passe-1"), 401, "invalid_credentials")
    unknown = assert_problem(login(client, "inconnu@exemple.cd", GOOD_PASSWORD), 401, "invalid_credentials")
    assert wrong["detail"] == unknown["detail"]
    assert client.cookies.get(COOKIE_NAME) is None


def test_repeated_failures_are_throttled_with_retry_after(world: World) -> None:
    client = new_client(build_app(world))
    statuses = [login(client, ADMIN_A, "mauvais-mot-de-passe-1") for _ in range(8)]
    codes = [r.status_code for r in statuses]
    assert codes[0] == 401 and 429 in codes
    first_block = codes.index(429)
    assert set(codes[:first_block]) == {401}
    blocked = assert_problem(statuses[first_block], 429, "too_many_attempts")
    assert int(statuses[first_block].headers["retry-after"]) >= 1
    assert blocked["detail"]
    # Même avec le bon mot de passe, le compte reste bloqué.
    assert_problem(login(client, ADMIN_A), 429, "too_many_attempts")


def test_login_body_never_accepts_a_company_identifier(world: World) -> None:
    client = new_client(build_app(world))
    body = {"email": ADMIN_A, "password": GOOD_PASSWORD, "entreprise_id": world.company_b}
    problem = assert_problem(client.post("/api/v1/auth/login", json=body), 422, "validation_error")
    assert GOOD_PASSWORD not in str(problem)  # la validation n'écho jamais la valeur reçue


def test_login_with_a_company_the_user_does_not_belong_to_is_refused(world: World) -> None:
    client = new_client(build_app(world))
    assert_problem(login(client, ADMIN_A, entreprise="beta"), 403, "company_forbidden")
    assert_problem(login(client, ADMIN_A, entreprise="inconnue"), 403, "company_forbidden")
    assert_problem(login(client, ADMIN_A, "mauvais-mot-de-passe-1", entreprise="beta"), 401, "invalid_credentials")
    assert client.cookies.get(COOKIE_NAME) is None


def test_relogin_rotates_the_session_and_kills_the_previous_token(world: World) -> None:
    app = build_app(world)
    client = new_client(app)
    login_ok(client, ADMIN_A)
    first = client.cookies.get(COOKIE_NAME)
    assert first
    login_ok(client, ADMIN_A)
    second = client.cookies.get(COOKIE_NAME)
    assert second and second != first
    replay = new_client(app).get(ME, headers={"Cookie": f"{COOKIE_NAME}={first}"})
    assert_problem(replay, 401, "session_expired")


# -- session -------------------------------------------------------------------------------------------
def test_protected_routes_need_a_session(world: World) -> None:
    client = new_client(build_app(world))
    assert_problem(client.get(ME), 401, "session_required")
    assert_problem(client.get(f"/api/v1/notes/{NOTE_A}"), 401, "session_required")
    assert_problem(client.get("/api/v1/whoami"), 401, "session_required")


def test_garbage_cookie_is_refused_and_cleared(world: World) -> None:
    client = new_client(build_app(world))
    response = client.get(ME, headers={"Cookie": f"{COOKIE_NAME}=n-importe-quoi"})
    assert_problem(response, 401, "session_expired")
    assert "Max-Age=0" in response.headers["set-cookie"]


def test_idle_session_expires(world: World) -> None:
    client = new_client(build_app(world))
    login_ok(client, ADMIN_A)
    assert client.get(ME).status_code == 200
    world.clock.advance(minutes=31)
    assert_problem(client.get(ME), 401, "session_expired")


def test_logout_revokes_the_session_for_good(world: World) -> None:
    app = build_app(world)
    client = new_client(app)
    csrf = login_ok(client, ADMIN_A)
    token = client.cookies.get(COOKIE_NAME)
    assert token
    assert_problem(client.post("/api/v1/auth/logout"), 403, "csrf_failed")
    out = client.post("/api/v1/auth/logout", headers=csrf_headers(csrf))
    assert out.status_code == 204 and "Max-Age=0" in out.headers["set-cookie"]
    replay = new_client(app).get(ME, headers={"Cookie": f"{COOKIE_NAME}={token}"})
    assert_problem(replay, 401, "session_expired")


# -- CSRF -------------------------------------------------------------------------------------------------
def test_csrf_is_required_on_unsafe_methods_only(world: World) -> None:
    client = new_client(build_app(world))
    csrf = login_ok(client, ADMIN_A)
    assert client.get(f"/api/v1/notes/{NOTE_A}").status_code == 200  # méthode sûre : sans jeton
    payload = {"texte": "bonjour"}
    assert_problem(client.post("/api/v1/notes", json=payload), 403, "csrf_failed")
    wrong = {"X-CSRF-Token": "0" * 64}
    assert_problem(client.post("/api/v1/notes", json=payload, headers=wrong), 403, "csrf_failed")
    ok = client.post("/api/v1/notes", json=payload, headers=csrf_headers(csrf))
    assert ok.status_code == 201 and ok.json()["texte"] == "bonjour"


def test_csrf_token_of_another_session_is_refused(world: World) -> None:
    app = build_app(world)
    one, two = new_client(app), new_client(app)
    login_ok(one, ADMIN_A)
    other = login_ok(two, ADMIN_A)
    assert_problem(
        one.post("/api/v1/notes", json={"texte": "x"}, headers=csrf_headers(other)), 403, "csrf_failed"
    )


# -- entreprise issue de la session (R5) --------------------------------------------------------------
def test_company_comes_from_the_session_never_from_the_request(world: World) -> None:
    client = new_client(build_app(world))
    login_ok(client, ADMIN_A)
    own = client.get(f"/api/v1/notes/{NOTE_A}")
    assert own.status_code == 200 and own.json()["texte"] == TEXT_A
    spoofed = (
        client.get(
            f"/api/v1/notes/{NOTE_B}",
            params={"entreprise_id": world.company_b, "entreprise": "beta"},
        ),
        client.get(
            f"/api/v1/notes/{NOTE_B}",
            headers={"X-Entreprise": "beta", "X-Entreprise-Id": world.company_b},
        ),
    )
    for response in spoofed:
        assert_problem(response, 404, "note_not_found")
        assert TEXT_B not in response.text
    assert client.get("/api/v1/whoami").json()["slug"] == "acme"


def test_single_membership_user_gets_its_company_automatically(world: World) -> None:
    client = new_client(build_app(world))
    login_ok(client, ADMIN_B)
    assert client.get("/api/v1/whoami").json() == {"slug": "beta", "role": "administrateur"}


def test_multi_company_user_chooses_then_switches_with_a_new_session(world: World) -> None:
    app = build_app(world)
    client = new_client(app)
    csrf = login_ok(client, MULTI)  # deux appartenances, aucun slug : pas d'entreprise
    me = client.get(ME).json()
    assert me["entreprise"] is None and {c["slug"] for c in me["entreprises"]} == {"acme", "beta"}
    assert_problem(client.get("/api/v1/whoami"), 403, "company_required")
    first = client.cookies.get(COOKIE_NAME)

    switched = client.post("/api/v1/auth/company", json={"entreprise": "acme"}, headers=csrf_headers(csrf))
    assert switched.status_code == 200, switched.text
    assert switched.json()["entreprise"]["slug"] == "acme"
    assert client.cookies.get(COOKIE_NAME) != first  # rotation
    assert client.get("/api/v1/whoami").json() == {"slug": "acme", "role": "lecteur"}
    csrf = switched.json()["csrf_token"]
    beta = client.post("/api/v1/auth/company", json={"entreprise": "beta"}, headers=csrf_headers(csrf))
    assert beta.status_code == 200 and client.get("/api/v1/whoami").json()["role"] == "administrateur"


def test_switching_to_a_foreign_or_unknown_company_is_refused(world: World) -> None:
    client = new_client(build_app(world))
    csrf = login_ok(client, ADMIN_A)
    for slug in ("beta", "inconnue"):
        refused = client.post("/api/v1/auth/company", json={"entreprise": slug}, headers=csrf_headers(csrf))
        assert_problem(refused, 403, "company_forbidden")
    assert client.get("/api/v1/whoami").json()["slug"] == "acme"  # la session n'a pas bougé


def test_revoked_membership_takes_effect_on_the_next_request(world: World) -> None:
    client = new_client(build_app(world))
    login_ok(client, ADMIN_A)
    assert client.get(f"/api/v1/notes/{NOTE_A}").status_code == 200
    with Session(world.control) as db:
        db.execute(update(Appartenance).values(actif=False).where(Appartenance.entreprise_id == world.company_a))
        db.commit()
    assert_problem(client.get(f"/api/v1/notes/{NOTE_A}"), 403, "company_forbidden")


def test_suspended_company_is_refused_but_the_session_still_answers_me(world: World) -> None:
    client = new_client(build_app(world))
    login_ok(client, ADMIN_A)
    assert client.get(f"/api/v1/notes/{NOTE_A}").status_code == 200
    set_company(world.control, world.company_a, statut="suspendue")
    world.runtime.invalidate(world.company_a)
    assert_problem(client.get(f"/api/v1/notes/{NOTE_A}"), 403, "company_suspended")
    me = client.get(ME).json()
    assert me["entreprise"]["statut"] == "suspendue"  # l'interface peut afficher l'écran d'abonnement


# -- droits ---------------------------------------------------------------------------------------------------
def test_missing_permission_is_refused_with_the_permission_named(world: World) -> None:
    client = new_client(build_app(world))
    csrf = login_ok(client, READER_A)
    assert client.get(f"/api/v1/notes/{NOTE_A}").status_code == 200
    denied = client.post("/api/v1/notes", json={"texte": "x"}, headers=csrf_headers(csrf))
    body = assert_problem(denied, 403, "permission_denied")
    assert body["permission"] == "ventes.create"


def test_role_without_any_permission_can_only_use_company_level_routes(world: World) -> None:
    client = new_client(build_app(world))
    login_ok(client, NOBODY_A)
    assert_problem(client.get(f"/api/v1/notes/{NOTE_A}"), 403, "permission_denied")
    assert client.get("/api/v1/whoami").status_code == 200  # require_company : sans permission


def test_created_data_stays_in_its_company(world: World) -> None:
    app = build_app(world)
    a, b = new_client(app), new_client(app)
    csrf_a = login_ok(a, ADMIN_A)
    login_ok(b, ADMIN_B)
    created = a.post("/api/v1/notes", json={"texte": "privé"}, headers=csrf_headers(csrf_a)).json()
    assert a.get(f"/api/v1/notes/{created['id']}").status_code == 200
    assert_problem(b.get(f"/api/v1/notes/{created['id']}"), 404, "note_not_found")


# -- mot de passe temporaire -----------------------------------------------------------------------------
def test_temporary_password_only_allows_changing_it(world: World) -> None:
    app = build_app(world)
    client = new_client(app)
    response = login(client, TEMP, world.temp_password)
    assert response.status_code == 200 and response.json()["must_change_password"] is True
    csrf = response.json()["csrf_token"]
    assert_problem(client.get(f"/api/v1/notes/{NOTE_A}"), 403, "password_change_required")
    assert_problem(client.get("/api/v1/whoami"), 403, "password_change_required")
    assert client.get(ME).json()["must_change_password"] is True

    wrong = {"current_password": "mauvais-mot-de-passe-1", "new_password": NEW_PASSWORD}
    assert_problem(client.post("/api/v1/auth/password", json=wrong, headers=csrf_headers(csrf)), 401, "invalid_credentials")
    weak = {"current_password": world.temp_password, "new_password": "12345678"}
    assert client.post("/api/v1/auth/password", json=weak, headers=csrf_headers(csrf)).status_code == 422
    good = {"current_password": world.temp_password, "new_password": NEW_PASSWORD}
    done = client.post("/api/v1/auth/password", json=good, headers=csrf_headers(csrf))
    assert done.status_code == 204 and "Max-Age=0" in done.headers["set-cookie"]

    assert_problem(login(new_client(app), TEMP, world.temp_password), 401, "invalid_credentials")
    again = new_client(app)
    assert login(again, TEMP, NEW_PASSWORD).json()["must_change_password"] is False
    assert again.get(f"/api/v1/notes/{NOTE_A}").status_code == 200


def test_changing_the_password_revokes_every_session(world: World) -> None:
    app = build_app(world)
    one, two = new_client(app), new_client(app)
    csrf = login_ok(one, ADMIN_A)
    login_ok(two, ADMIN_A)
    body = {"current_password": GOOD_PASSWORD, "new_password": NEW_PASSWORD}
    assert one.post("/api/v1/auth/password", json=body, headers=csrf_headers(csrf)).status_code == 204
    assert_problem(two.get(ME), 401, "session_expired")
