"""Brique D6 : utilisateurs de l'entreprise : liste, création, rôle, désactivation, mot de passe.

Mêmes cinq contrôles que la matrice de D2 (sans session, sans droit, entreprise suspendue, ressource
d'une autre entreprise, données de la bonne entreprise) mais sur les routeurs de D6 seulement :
les tests existants ne sont pas modifiés.
"""

from __future__ import annotations

import logging
import threading
import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from tests.plateforme import api_world as aw
from tests.plateforme import d6_world as d6w
from tests.plateforme.api_helpers import assert_problem
from tests.plateforme.api_world import (
    ADMIN_A,
    ADMIN_B,
    MULTI,
    NEW_PASSWORD,
    NOBODY_A,
    READER_A,
    csrf_headers,
    login,
    new_client,
)
from tests.plateforme.conftest import GOOD_PASSWORD
from tests.plateforme.d6_world import (
    D6,
    OWNER_A,
    OWNER_B,
    PEER_A,
    PEER_B,
    ROLES,
    USERS,
    build,
    journal,
    logged_in,
    set_membership,
    table_text,
    tenant_audit_text,
    uid,
)
from tests.plateforme.test_runtime import set_company
from vorpal.plateforme.api.guards import tenant_routes
from vorpal.plateforme.catalog import load_catalog
from vorpal.plateforme.control import team
from vorpal.plateforme.control.models import CleIdempotence, Role, Utilisateur
from vorpal.plateforme.security.rbac import known_permissions

# Fixtures (rattachées par nom : pytest les trouve dans ce module).
box = aw.box
strategy = aw.strategy
world = aw.world
d6 = d6w.d6

ME = "/api/v1/auth/me"
EXPECTED_ITEM = {
    "id", "email", "nom", "role", "actif", "compte_actif", "must_change_password", "created_at",
    "version", "etag", "updated_at",
}


def _h(csrf: str, **extra: str) -> dict[str, str]:
    return {**csrf_headers(csrf), **extra}


def _etag(client: TestClient, user_id: str) -> str:
    return client.get(f"{USERS}/{user_id}").headers["ETag"]


def _create(client: TestClient, csrf: str, role_id: str, email: str = "nouveau@exemple.cd", **hdr: str):
    return client.post(
        USERS, json={"email": email, "nom": "Nouveau", "role_id": role_id}, headers=_h(csrf, **hdr)
    )


def _strip(body: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in body.items() if k not in ("request_id", "instance")}


# -- lecture ---------------------------------------------------------------------------------------
def test_the_list_holds_only_the_company_members_and_no_secret(d6: D6) -> None:
    client, _ = logged_in(build(d6.world), ADMIN_A)
    response = client.get(USERS)
    assert response.status_code == 200, response.text
    items = response.json()["items"]
    emails = {i["email"] for i in items}
    assert {ADMIN_A, READER_A, NOBODY_A, MULTI, OWNER_A, PEER_A} <= emails
    assert not emails & {ADMIN_B, OWNER_B, PEER_B}
    assert all(set(i) == EXPECTED_ITEM for i in items)
    assert all(i["etag"] == f'"v{i["version"]}"' for i in items)
    lowered = response.text.lower()
    assert "argon2" not in lowered and "hash" not in lowered and "totp" not in lowered


def test_pagination_sort_filter_and_cursor_binding(d6: D6) -> None:
    app = build(d6.world)
    client, _ = logged_in(app, ADMIN_A)
    everyone = [i["email"] for i in client.get(f"{USERS}?limit=100").json()["items"]]
    assert everyone == sorted(everyone)
    seen: list[str] = []
    cursor = None
    for _ in range(10):
        url = f"{USERS}?limit=3" + (f"&cursor={cursor}" if cursor else "")
        page = client.get(url).json()
        seen += [i["email"] for i in page["items"]]
        cursor = page["next_cursor"]
        if not page["has_more"]:
            break
    assert seen == everyone
    first = client.get(f"{USERS}?limit=1&sort=-email").json()
    assert first["items"][0]["email"] == everyone[-1]
    only = client.get(f"{USERS}?filter[role][eq]=comptable").json()["items"]
    assert [i["email"] for i in only] == [PEER_A]
    assert client.get(f"{USERS}?filter[actif][eq]=false").json()["items"] == []
    assert_problem(client.get(f"{USERS}?role=x"), 422, "invalid_query")
    issued = client.get(f"{USERS}?limit=1").json()["next_cursor"]
    other, _ = logged_in(app, ADMIN_B)
    assert_problem(other.get(f"{USERS}?limit=1&cursor={issued}"), 400, "invalid_cursor")


def test_a_foreign_or_unknown_user_gets_the_same_404(d6: D6) -> None:
    client, csrf = logged_in(build(d6.world), ADMIN_A)
    foreign = assert_problem(client.get(f"{USERS}/{uid(d6, PEER_B)}"), 404, "user_not_found")
    unknown = assert_problem(client.get(f"{USERS}/{uuid.uuid4()}"), 404, "user_not_found")
    assert _strip(foreign) == _strip(unknown)
    target = f"{USERS}/{uid(d6, PEER_B)}"
    headers = _h(csrf, **{"If-Match": '"v1"'})
    role = {"role_id": d6.roles_a["lecteur"]}
    for response in (
        client.put(f"{target}/role", json=role, headers=headers),
        client.post(f"{target}/deactivate", headers=headers),
        client.post(f"{target}/reactivate", headers=headers),
        client.post(f"{target}/reset-password", headers=headers),
    ):
        assert_problem(response, 404, "user_not_found")
    with Session(d6.world.control) as db:
        assert team.get_member(db, d6.world.company_b, uid(d6, PEER_B)).actif is True


def test_roles_are_the_company_copies_with_what_the_caller_may_assign(d6: D6) -> None:
    admin, _ = logged_in(build(d6.world), ADMIN_A)
    items = {r["code"]: r for r in admin.get(ROLES).json()["items"]}
    ids = {r["id"] for r in items.values()}
    # le monde de D2 ajoute aussi un rôle d'entreprise sans permission (« sans_droit »)
    assert set(d6.roles_a.values()) <= ids
    assert not ids & set(d6.roles_b.values())
    assert items["proprietaire"]["assignable"] is False
    assert items["administrateur"]["assignable"] is True and items["lecteur"]["assignable"] is True


# -- création ----------------------------------------------------------------------------------------
def test_create_returns_a_temporary_password_once_and_forces_the_change(d6: D6) -> None:
    app = build(d6.world)
    admin, csrf = logged_in(app, ADMIN_A)
    response = _create(admin, csrf, d6.roles_a["vendeur"], "New.User@Exemple.cd")
    assert response.status_code == 201, response.text
    body = response.json()
    temp = body["temporary_password"]
    assert len(temp) == 8 and body["email"] == "new.user@exemple.cd"
    assert body["role"]["code"] == "vendeur" and body["must_change_password"] is True
    assert response.headers["ETag"] == '"v1"'
    assert response.headers["Location"].endswith(f"{USERS}/{body['id']}")
    assert "temporary_password" not in admin.get(f"{USERS}/{body['id']}").json()
    newbie = new_client(app)
    opened = login(newbie, "new.user@exemple.cd", temp)
    assert opened.status_code == 200 and opened.json()["must_change_password"] is True
    assert_problem(newbie.get(USERS), 403, "password_change_required")
    change = newbie.post(
        "/api/v1/auth/password",
        json={"current_password": temp, "new_password": NEW_PASSWORD},
        headers=csrf_headers(opened.json()["csrf_token"]),
    )
    assert change.status_code == 204, change.text
    assert login(newbie, "new.user@exemple.cd", NEW_PASSWORD).status_code == 200
    assert newbie.get(ME).json()["role"] == "vendeur"


def test_create_refuses_existing_identifiers_with_one_generic_answer(d6: D6) -> None:
    admin, csrf = logged_in(build(d6.world), ADMIN_A)
    here = _create(admin, csrf, d6.roles_a["lecteur"], READER_A.upper())
    elsewhere = _create(admin, csrf, d6.roles_a["lecteur"], ADMIN_B)
    one = assert_problem(here, 409, "user_exists")
    assert _strip(one) == _strip(assert_problem(elsewhere, 409, "user_exists"))
    assert ADMIN_B not in elsewhere.text


def test_create_checks_the_role_and_the_body(d6: D6) -> None:
    admin, csrf = logged_in(build(d6.world), ADMIN_A)
    with Session(d6.world.control) as db:
        default_role = db.query(Role).filter(Role.entreprise_id.is_(None)).first()
        assert default_role is not None
    for role_id in (d6.roles_b["lecteur"], str(uuid.uuid4()), default_role.id):
        assert_problem(_create(admin, csrf, role_id), 404, "role_not_found")
    assert_problem(_create(admin, csrf, d6.roles_a["proprietaire"]), 403, "role_forbidden")
    assert _create(admin, csrf, d6.roles_a["administrateur"], "adm2@exemple.cd").status_code == 201
    body = {"email": "x@exemple.cd", "nom": "X", "role_id": d6.roles_a["lecteur"]}
    assert_problem(admin.post(USERS, json={**body, "entreprise_id": "b"}, headers=_h(csrf)), 422,
                   "validation_error")
    assert_problem(admin.post(USERS, json={**body, "email": "pas-un-email"}, headers=_h(csrf)),
                   422, "invalid_email")


def test_create_with_an_idempotency_key_replays_without_the_secret(d6: D6) -> None:
    admin, csrf = logged_in(build(d6.world), ADMIN_A)
    role = d6.roles_a["lecteur"]
    first = _create(admin, csrf, role, "idem@exemple.cd", **{"Idempotency-Key": "d6-key-0001"})
    assert first.status_code == 201 and first.json()["temporary_password"]
    replay = _create(admin, csrf, role, "idem@exemple.cd", **{"Idempotency-Key": "d6-key-0001"})
    assert replay.status_code == 201 and replay.headers["Idempotent-Replayed"] == "true"
    assert replay.json()["id"] == first.json()["id"] and replay.json()["temporary_password"] is None
    assert first.json()["temporary_password"] not in table_text(d6.world, CleIdempotence)
    other = _create(admin, csrf, role, "autre@exemple.cd", **{"Idempotency-Key": "d6-key-0001"})
    assert_problem(other, 422, "idempotency_key_reuse")
    emails = [i["email"] for i in admin.get(f"{USERS}?limit=100").json()["items"]]
    assert emails.count("idem@exemple.cd") == 1


def test_without_the_permission_nothing_is_readable_or_writable(d6: D6) -> None:
    app = build(d6.world)
    for email in (READER_A, NOBODY_A):
        client, csrf = logged_in(app, email)
        assert_problem(client.get(USERS), 403, "permission_denied")
        assert_problem(_create(client, csrf, d6.roles_a["lecteur"]), 403, "permission_denied")


# -- rôle ----------------------------------------------------------------------------------------------
def test_role_change_needs_if_match_and_takes_effect_immediately(d6: D6) -> None:
    app = build(d6.world)
    admin, csrf = logged_in(app, ADMIN_A)
    peer, _ = logged_in(app, PEER_A)
    assert peer.get(ME).json()["role"] == "comptable"
    path = f"{USERS}/{uid(d6, PEER_A)}/role"
    body = {"role_id": d6.roles_a["lecteur"]}
    assert_problem(admin.put(path, json=body, headers=_h(csrf)), 428, "precondition_required")
    stale = admin.put(path, json=body, headers=_h(csrf, **{"If-Match": '"v9"'}))
    assert_problem(stale, 412, "version_conflict")
    assert stale.headers["ETag"] == '"v1"'
    ok = admin.put(path, json=body, headers=_h(csrf, **{"If-Match": '"v1"'}))
    assert ok.status_code == 200 and ok.json()["role"]["code"] == "lecteur"
    assert ok.json()["version"] == 2 and ok.headers["ETag"] == '"v2"'
    assert peer.get(ME).json()["role"] == "lecteur"


def test_no_privilege_escalation_and_owners_are_protected_from_administrators(d6: D6) -> None:
    admin, csrf = logged_in(build(d6.world), ADMIN_A)
    peer_path = f"{USERS}/{uid(d6, PEER_A)}"
    owner_path = f"{USERS}/{uid(d6, OWNER_A)}"
    headers = _h(csrf, **{"If-Match": '"v1"'})
    owner_role = {"role_id": d6.roles_a["proprietaire"]}
    assert_problem(admin.put(f"{peer_path}/role", json=owner_role, headers=headers), 403,
                   "role_forbidden")
    lecteur = {"role_id": d6.roles_a["lecteur"]}
    for response in (
        admin.put(f"{owner_path}/role", json=lecteur, headers=headers),
        admin.post(f"{owner_path}/deactivate", headers=headers),
        admin.post(f"{owner_path}/reset-password", headers=headers),
    ):
        assert_problem(response, 403, "role_forbidden")


def test_nobody_changes_their_own_role_or_state(d6: D6) -> None:
    admin, csrf = logged_in(build(d6.world), ADMIN_A)
    path = f"{USERS}/{uid(d6, ADMIN_A)}"
    headers = _h(csrf, **{"If-Match": '"v1"'})
    assert_problem(admin.put(f"{path}/role", json={"role_id": d6.roles_a["lecteur"]},
                             headers=headers), 409, "self_change")
    assert_problem(admin.post(f"{path}/deactivate", headers=headers), 409, "self_change")
    assert_problem(admin.post(f"{path}/reset-password", headers=headers), 409, "self_change")


# -- désactivation ---------------------------------------------------------------------------------------
def test_deactivation_revokes_sessions_blocks_login_and_is_reversible(d6: D6) -> None:
    app = build(d6.world)
    admin, csrf = logged_in(app, ADMIN_A)
    peer, _ = logged_in(app, PEER_A)
    path = f"{USERS}/{uid(d6, PEER_A)}"
    assert_problem(admin.post(f"{path}/deactivate", headers=_h(csrf)), 428, "precondition_required")
    done = admin.post(f"{path}/deactivate", headers=_h(csrf, **{"If-Match": '"v1"'}))
    assert done.status_code == 200 and done.json()["actif"] is False
    assert_problem(peer.get(ME), 401, "session_expired")
    again = new_client(app)
    assert_problem(login(again, PEER_A, GOOD_PASSWORD, entreprise="acme"), 403, "company_forbidden")
    assert admin.post(f"{path}/deactivate", headers=_h(csrf, **{"If-Match": '"v2"'})).status_code == 200
    back = admin.post(f"{path}/reactivate", headers=_h(csrf, **{"If-Match": '"v2"'}))
    assert back.status_code == 200 and back.json()["actif"] is True
    assert login(new_client(app), PEER_A, GOOD_PASSWORD).status_code == 200


def test_deactivating_in_one_company_leaves_the_other_membership_untouched(d6: D6) -> None:
    app = build(d6.world)
    admin, csrf = logged_in(app, ADMIN_A)
    multi_b, _ = logged_in(app, MULTI, entreprise="beta")
    path = f"{USERS}/{uid(d6, MULTI)}"
    done = admin.post(f"{path}/deactivate", headers=_h(csrf, **{"If-Match": _etag(admin, uid(d6, MULTI))}))
    assert done.status_code == 200
    assert multi_b.get("/api/v1/whoami").status_code == 200


# -- dernier propriétaire --------------------------------------------------------------------------------
def test_the_last_owner_cannot_be_removed_even_by_themselves(d6: D6) -> None:
    owner, csrf = logged_in(build(d6.world), OWNER_A)
    path = f"{USERS}/{uid(d6, OWNER_A)}"
    headers = _h(csrf, **{"If-Match": '"v1"'})
    assert_problem(owner.post(f"{path}/deactivate", headers=headers), 409, "last_owner")
    assert_problem(owner.put(f"{path}/role", json={"role_id": d6.roles_a["lecteur"]},
                             headers=headers), 409, "last_owner")
    with Session(d6.world.control) as db:  # un acteur qui n'est plus propriétaire actif
        actor = team.Actor(
            id=uid(d6, ADMIN_A), permissions=frozenset(), known=known_permissions(load_catalog()),
            is_owner=True,
        )
        with pytest.raises(team.LastOwnerError):
            team.set_member_active(db, entreprise_id=d6.world.company_a, actor=actor,
                                   user_id=uid(d6, OWNER_A), active=False,
                                   expected_version=None, now=d6w.NOW)


def test_an_owner_may_remove_another_owner_while_one_remains(d6: D6) -> None:
    app = build(d6.world)
    owner, csrf = logged_in(app, OWNER_A)
    created = _create(owner, csrf, d6.roles_a["proprietaire"], "owner2@exemple.cd")
    assert created.status_code == 201, created.text
    path = f"{USERS}/{created.json()['id']}"
    off = owner.post(f"{path}/deactivate", headers=_h(csrf, **{"If-Match": '"v1"'}))
    assert off.status_code == 200 and off.json()["actif"] is False
    on = owner.post(f"{path}/reactivate", headers=_h(csrf, **{"If-Match": '"v2"'}))
    assert on.status_code == 200 and on.json()["actif"] is True


def test_two_owners_cannot_remove_each_other_concurrently(d6: D6) -> None:
    world_ = d6.world
    if world_.control.dialect.name != "postgresql":
        pytest.skip("Concurrence réelle : PostgreSQL seulement (SQLite n'a pas de verrou de ligne).")
    app = build(world_)
    first, csrf1 = logged_in(app, OWNER_A)
    created = _create(first, csrf1, d6.roles_a["proprietaire"], "owner2@exemple.cd")
    second_email = "owner2@exemple.cd"
    second_id = created.json()["id"]
    # le second propriétaire doit changer son mot de passe temporaire pour agir
    set_membership(world_, second_id, world_.company_a, actif=True)
    with Session(world_.control) as db:
        user = db.get(Utilisateur, second_id)
        assert user is not None
        user.mot_de_passe_temporaire = False
        db.commit()
    temp = created.json()["temporary_password"]
    second = new_client(app)
    opened = login(second, second_email, temp)
    csrf2 = opened.json()["csrf_token"]
    results: list[Any] = []
    barrier = threading.Barrier(2)

    def go(client: TestClient, csrf: str, target: str) -> None:
        version = _etag(client, target)
        barrier.wait()
        results.append(client.post(f"{USERS}/{target}/deactivate",
                                   headers=_h(csrf, **{"If-Match": version})))

    threads = [
        threading.Thread(target=go, args=(first, csrf1, second_id)),
        threading.Thread(target=go, args=(second, csrf2, uid(d6, OWNER_A))),
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(r.status_code for r in results) == [200, 409]
    assert next(r for r in results if r.status_code == 409).json()["code"] == "last_owner"


# -- mot de passe ----------------------------------------------------------------------------------------
def test_reset_gives_a_temporary_password_once_and_cuts_the_old_access(d6: D6, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    app = build(d6.world)
    admin, csrf = logged_in(app, ADMIN_A)
    peer, _ = logged_in(app, PEER_A)
    path = f"{USERS}/{uid(d6, PEER_A)}/reset-password"
    response = admin.post(path, headers=_h(csrf))
    assert response.status_code == 200, response.text
    temp = response.json()["temporary_password"]
    assert len(temp) == 8 and response.json()["must_change_password"] is True
    assert "no-store" in response.headers["Cache-Control"]
    assert_problem(peer.get(ME), 401, "session_expired")
    assert login(new_client(app), PEER_A, GOOD_PASSWORD).status_code == 401
    assert login(new_client(app), PEER_A, temp).json()["must_change_password"] is True
    blob = (
        repr([r.details for r in journal(d6.world)])
        + table_text(d6.world, CleIdempotence)
        + tenant_audit_text(d6.world, d6.world.company_a)
        + caplog.text
    )
    assert temp not in blob
    assert "temporary_password" not in blob


def test_reset_is_refused_for_an_account_shared_with_another_company(d6: D6) -> None:
    admin, csrf = logged_in(build(d6.world), ADMIN_A)
    path = f"{USERS}/{uid(d6, MULTI)}/reset-password"
    assert_problem(admin.post(path, headers=_h(csrf)), 409, "user_shared")


# -- audit -----------------------------------------------------------------------------------------------
def test_every_write_leaves_a_trace_in_both_journals(d6: D6) -> None:
    app = build(d6.world)
    admin, csrf = logged_in(app, ADMIN_A)
    created = _create(admin, csrf, d6.roles_a["lecteur"], "trace@exemple.cd")
    peer = f"{USERS}/{uid(d6, PEER_A)}"
    steps = [
        admin.put(f"{peer}/role", json={"role_id": d6.roles_a["lecteur"]},
                  headers=_h(csrf, **{"If-Match": '"v1"'})),
        admin.post(f"{peer}/deactivate", headers=_h(csrf, **{"If-Match": '"v2"'})),
        admin.post(f"{peer}/reactivate", headers=_h(csrf, **{"If-Match": '"v3"'})),
        admin.post(f"{peer}/reset-password", headers=_h(csrf)),
    ]
    assert created.status_code == 201 and all(r.status_code == 200 for r in steps), [
        r.text for r in steps
    ]
    wanted = {"user.create", "user.role_change", "user.deactivate", "user.reactivate",
              "user.password_reset"}
    rows = journal(d6.world)
    assert wanted <= {r.action for r in rows}
    for row in rows:
        assert row.acteur_id == uid(d6, ADMIN_A) and row.entreprise_id == d6.world.company_a
        assert row.details["request_id"] and "cible" in row.details
    assert created.headers["X-Request-ID"] == journal(d6.world, "user.create")[0].details["request_id"]
    audit = tenant_audit_text(d6.world, d6.world.company_a)
    assert all(action in audit for action in wanted)


# -- matrice d'isolation de D6 ---------------------------------------------------------------------------
D6_PREFIXES = (USERS, ROLES, "/api/v1/company")


def _rows(app: Any) -> list[Any]:
    return [r for r in tenant_routes(app) if r.path.startswith(D6_PREFIXES)]


def _spec(row: Any, d6: D6, side: int) -> tuple[str, dict[str, Any] | None, str | None]:
    """(chemin, corps, ressource dont on lit la version) pour une route, côté 0 (acme) ou 1 (beta)."""
    peer = uid(d6, (PEER_A, PEER_B)[side])
    roles = (d6.roles_a, d6.roles_b)[side]
    path = row.path.replace("{user_id}", peer)
    key = (row.method, row.path)
    if key == ("PATCH", "/api/v1/company"):
        return path, {"adresse": f"Adresse {side}"}, "/api/v1/company"
    if key == ("POST", USERS):
        return path, {"email": f"m{uuid.uuid4().hex[:8]}@exemple.cd", "nom": "M",
                      "role_id": roles["lecteur"]}, None
    if key == ("PUT", f"{USERS}/{{user_id}}/role"):
        return path, {"role_id": roles["comptable"]}, f"{USERS}/{peer}"
    if row.method == "POST":
        return path, None, f"{USERS}/{peer}"
    if row.method == "GET":
        return path, None, None
    pytest.fail(f"route D6 absente de la matrice : {row.method} {row.path}")


def _call(client: TestClient, csrf: str | None, row: Any, spec: Any, version: str | None) -> Any:
    path, body, _ = spec
    headers = _h(csrf) if csrf else {}
    if version and row.method != "GET":
        headers["If-Match"] = version
    return client.request(row.method, path, json=body, headers=headers)


def _reset_peers(d6: D6) -> None:
    set_membership(d6.world, uid(d6, PEER_A), d6.world.company_a, actif=True,
                   role_id=d6.roles_a["comptable"])
    set_membership(d6.world, uid(d6, PEER_B), d6.world.company_b, actif=True,
                   role_id=d6.roles_b["comptable"])


def test_matrix_covers_every_d6_route_and_serves_the_owner_company_only(d6: D6) -> None:
    app = build(d6.world)
    rows = _rows(app)
    assert len(rows) >= 10
    forbidden = (PEER_B, OWNER_B, ADMIN_B, d6.world.company_b)
    for email, side in ((ADMIN_A, 0), (ADMIN_B, 1)):
        client, csrf = logged_in(app, email)
        for row in rows:
            _reset_peers(d6)
            spec = _spec(row, d6, side)
            version = client.get(spec[2]).headers.get("ETag") if spec[2] else None
            response = _call(client, csrf, row, spec, version)
            assert response.status_code in (200, 201), (row.method, row.path, response.text)
            if side == 0:
                assert not any(secret in response.text for secret in forbidden), row.path


def test_matrix_refuses_foreign_resources_without_revealing_them(d6: D6) -> None:
    app = build(d6.world)
    client, csrf = logged_in(app, ADMIN_A)
    for row in _rows(app):
        if "{user_id}" not in row.path:
            continue
        spec = _spec(row, d6, 1)  # cible de beta, session de acme
        response = _call(client, csrf, row, spec, '"v1"')
        assert_problem(response, 404, "user_not_found")
        assert PEER_B not in response.text


def test_matrix_refuses_anonymous_callers_and_callers_without_permission(d6: D6) -> None:
    app = build(d6.world)
    anonymous = new_client(app)
    nobody, csrf = logged_in(app, NOBODY_A)
    for row in _rows(app):
        spec = _spec(row, d6, 0)
        assert_problem(_call(anonymous, None, row, spec, '"v1"'), 401, "session_required")
        denied = assert_problem(_call(nobody, csrf, row, spec, '"v1"'), 403, "permission_denied")
        assert denied["permission"] in ("plateforme.users", "plateforme.company")


def test_matrix_refuses_a_suspended_company_on_every_route(d6: D6) -> None:
    app = build(d6.world)
    client_b, csrf_b = logged_in(app, ADMIN_B)
    set_company(d6.world.control, d6.world.company_b, statut="suspendue")
    d6.world.runtime.invalidate(d6.world.company_b)  # le statut est relu toutes les 30 s
    for row in _rows(app):
        spec = _spec(row, d6, 1)
        assert_problem(_call(client_b, csrf_b, row, spec, '"v1"'), 403, "company_suspended")
