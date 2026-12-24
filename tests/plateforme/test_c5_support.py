"""Brique C5 : accès de support de Vorpal (cahier §5.4 et §8.1), sur SQLite ET PostgreSQL.

Refus si désactivé, expiration automatique (à la seconde), actions marquées « support », aucun accès
sans octroi, lecture seule générée depuis la table des routes, isolation, une preuve d'audit par requête.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from tests.plateforme import api_world as aw
from tests.plateforme.api_helpers import assert_problem
from tests.plateforme.api_world import World, build_app, csrf_headers, login_ok, new_client
from tests.plateforme.conftest import GOOD_PASSWORD
from tests.plateforme.d6_world import D6, OWNER_A, OWNER_B, d6  # noqa: F401  (fixture)
from tests.plateforme.d8_flow import prepare_world
from vorpal.plateforme.api.guards import RouteInfo, tenant_routes
from vorpal.plateforme.api.modules.ventes import router as ventes_router
from vorpal.plateforme.api.routes import (
    approvals,
    company,
    imports,
    navigation,
    subscription,
    users,
)
from vorpal.plateforme.api.routes import support as support_routes
from vorpal.plateforme.audit.persistent_audit import PersistentAuditLog
from vorpal.plateforme.control.models import (
    Abonnement,
    Entreprise,
    JournalControle,
    OctroiSupport,
    Utilisateur,
)
from vorpal.plateforme.control.users import create_user
from vorpal.plateforme.security import support
from vorpal.plateforme.security.passwords import PasswordService
from vorpal.plateforme.security.totp import totp_code

box = aw.box
strategy = aw.strategy
world = aw.world

OPERATOR = "operateur@vorpal.cd"
ACTOR = f"support:{OPERATOR}"
BASE = "/api/v1"
SAFE = {"GET", "HEAD", "OPTIONS"}
MAX_SECONDS = 72 * 3600


@dataclass
class C5:
    d6: D6
    world: World
    app: FastAPI
    operator_id: str
    secret: str
    hasher: PasswordService


@pytest.fixture
def c5(d6: D6, hasher: PasswordService) -> C5:  # noqa: F811
    world = d6.world
    prepare_world(world)
    totp = world.services.totp
    assert totp is not None
    with Session(world.control) as db:
        user = create_user(db, email=OPERATOR, nom="Support", password=GOOD_PASSWORD, hasher=hasher)
        user.operateur_vorpal = True
        secret = totp.begin_enrollment(db, user).secret
        totp.confirm_enrollment(db, user.id, totp_code(secret, world.clock()))
        db.commit()
        operator_id = user.id
    app = build_app(
        world, ventes_router, users.router, company.router, navigation.router,
        imports.router, subscription.router, support_routes.router, approvals.router,
    )
    return C5(d6, world, app, operator_id, secret, hasher)


class Operator:
    """Navigateur de l'opérateur : mot de passe + TOTP, puis ouverture d'une entreprise."""

    def __init__(self, c5: C5) -> None:
        c5.world.clock.advance(seconds=30)  # un code TOTP ne sert qu'une fois
        self.client = new_client(c5.app)
        self.csrf = login_ok(
            self.client, OPERATOR, totp_code=totp_code(c5.secret, c5.world.clock())
        )

    def open(self, slug: str = "acme") -> Any:
        response = self.client.post(
            f"{BASE}/auth/company", json={"entreprise": slug}, headers=csrf_headers(self.csrf)
        )
        if response.status_code == 200:
            self.csrf = response.json()["csrf_token"]
        return response

    def get(self, path: str) -> Any:
        return self.client.get(BASE + path)

    def send(self, method: str, path: str, body: Any = None, **headers: str) -> Any:
        return self.client.request(
            method, BASE + path, json=body, headers={**csrf_headers(self.csrf), **headers}
        )


def opened(c5: C5, slug: str = "acme") -> Operator:
    operator = Operator(c5)
    response = operator.open(slug)
    assert response.status_code == 200, response.text
    return operator


def owner(c5: C5, email: str = OWNER_A) -> tuple[TestClient, str]:
    client = new_client(c5.app)
    return client, login_ok(client, email)


def add_grant(
    c5: C5,
    *,
    company_id: str | None = None,
    write: bool = False,
    duration: timedelta = timedelta(hours=1),
    beneficiary: str | None = None,
) -> str:
    """Ligne écrite directement (permet aussi les octrois forgés)."""
    now = c5.world.clock()
    with Session(c5.world.control) as db:
        row = OctroiSupport(
            entreprise_id=company_id or c5.world.company_a,
            accorde_par=c5.d6.ids[OWNER_A],
            beneficiaire_id=beneficiary or c5.operator_id,
            motif="intervention",
            debut_le=now,
            fin_le=now + duration,
            ecriture=write,
        )
        db.add(row)
        db.commit()
        return row.id


def audit_entries(c5: C5, company_id: str | None = None) -> list[Any]:
    with c5.world.runtime.acquire(company_id or c5.world.company_a) as tenant:
        return list(tenant.audit.entries)


def accesses(c5: C5) -> list[Any]:
    return [e for e in audit_entries(c5) if e.action == "SUPPORT_ACCESS"]


def fill(row: RouteInfo) -> str:
    path = row.path
    for name in row.path_params:
        path = path.replace("{" + name + "}", str(uuid.uuid4()))
    return path


def call(operator: Operator, row: RouteInfo) -> Any:
    body = None if row.method in ("GET", "DELETE") else {}
    return operator.client.request(
        row.method, fill(row), json=body, headers=csrf_headers(operator.csrf)
    )


def grant_body(**changes: Any) -> dict[str, Any]:
    return {"beneficiaire": OPERATOR, "motif": "dépannage", "duree_secondes": 3600, **changes}


# -- aucun accès sans octroi ; refus si désactivé ----------------------------------------------------
def test_no_access_without_a_grant(c5: C5) -> None:
    operator = Operator(c5)
    assert_problem(operator.open(), 403, "support_access_denied")
    assert_problem(operator.open("inconnue"), 403, "support_access_denied")
    assert_problem(operator.get("/whoami"), 403, "company_required")
    assert accesses(c5) == []


def test_refused_when_the_company_has_switched_support_off(c5: C5) -> None:
    add_grant(c5)
    operator = opened(c5)
    client, csrf = owner(c5)
    off = client.put(f"{BASE}/support/switch", json={"autorise": False}, headers=csrf_headers(csrf))
    assert off.status_code == 200, off.text
    assert off.json()["autorise"] is False and not any(g["actif"] for g in off.json()["octrois"])
    assert_problem(operator.get("/whoami"), 403, "support_disabled")  # requête suivante
    assert_problem(Operator(c5).open(), 403, "support_disabled")
    refused = client.post(f"{BASE}/support/grants", json=grant_body(), headers=csrf_headers(csrf))
    assert_problem(refused, 403, "support_disabled")
    on = client.put(f"{BASE}/support/switch", json={"autorise": True}, headers=csrf_headers(csrf))
    assert on.status_code == 200
    assert_problem(operator.get("/whoami"), 403, "support_access_denied")  # rien n'est restauré


def test_a_grant_forged_while_switched_off_gives_nothing(c5: C5) -> None:
    client, csrf = owner(c5)
    client.put(f"{BASE}/support/switch", json={"autorise": False}, headers=csrf_headers(csrf))
    add_grant(c5)
    assert_problem(Operator(c5).open(), 403, "support_disabled")


# -- expiration et révocation ------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("duration", "write"), [(timedelta(days=7), False), (timedelta(hours=72), True)]
)
def test_a_grant_expires_to_the_second(c5: C5, duration: timedelta, write: bool) -> None:
    add_grant(c5, duration=duration, write=write)
    end = c5.world.clock() + duration
    c5.world.clock.now = end - timedelta(seconds=90)
    operator = opened(c5)  # avance de 30 s
    c5.world.clock.now = end - timedelta(seconds=1)
    assert operator.get("/whoami").status_code == 200
    c5.world.clock.now = end
    assert_problem(operator.get("/whoami"), 403, "support_access_denied")


@pytest.mark.parametrize(
    ("duration", "write"),
    [(timedelta(days=7, seconds=1), False), (timedelta(hours=72, seconds=1), True)],
)
def test_a_grant_longer_than_the_limit_is_worthless(
    c5: C5, duration: timedelta, write: bool
) -> None:
    add_grant(c5, duration=duration, write=write)
    assert_problem(Operator(c5).open(), 403, "support_access_denied")


def test_a_grant_is_not_valid_before_it_starts(c5: C5) -> None:
    add_grant(c5)
    with Session(c5.world.control) as db, pytest.raises(support.SupportDeniedError):
        support.resolve_access(
            db, c5.operator_id, c5.world.company_a, c5.world.clock() - timedelta(seconds=1)
        )


def test_the_owner_grants_72_hours_at_most_then_revokes(c5: C5) -> None:
    client, csrf = owner(c5)
    headers = csrf_headers(csrf)
    url = f"{BASE}/support/grants"
    too_long = client.post(url, json=grant_body(duree_secondes=MAX_SECONDS + 1), headers=headers)
    assert_problem(too_long, 422, "grant_too_long")
    for bad in ({"motif": "   "}, {"duree_secondes": 0}, {"entreprise_id": c5.world.company_b}):
        assert client.post(url, json=grant_body(**bad), headers=headers).status_code == 422, bad
    stranger = client.post(url, json=grant_body(beneficiaire=OWNER_B), headers=headers)
    assert_problem(stranger, 422, "invalid_operator")
    created = client.post(url, json=grant_body(duree_secondes=MAX_SECONDS), headers=headers)
    assert created.status_code == 201, created.text
    assert created.json()["ecriture"] is False and created.json()["actif"] is True
    operator = opened(c5)
    assert operator.get("/whoami").status_code == 200
    revoked = client.delete(f"{url}/{created.json()['id']}", headers=headers)
    assert revoked.status_code == 200 and revoked.json()["revoque_le"] is not None
    assert revoked.json()["actif"] is False
    assert_problem(operator.get("/whoami"), 403, "support_access_denied")
    again = client.delete(f"{url}/{created.json()['id']}", headers=headers)
    assert again.json()["revoque_le"] == revoked.json()["revoque_le"]
    assert_problem(client.delete(f"{url}/{uuid.uuid4()}", headers=headers), 404, "grant_not_found")
    actions = [e.action for e in audit_entries(c5) if e.action.startswith("support.")]
    assert actions == ["support.grant", "support.revoke"]
    with Session(c5.world.control) as db:
        journal = set(db.scalars(select(JournalControle.action)))
    assert {"support.grant", "support.revoke", "support.session.open"} <= journal


def test_only_the_owner_manages_support(c5: C5) -> None:
    client = new_client(c5.app)
    csrf = login_ok(client, aw.ADMIN_A)  # administrateur : pas de plateforme.support
    assert_problem(client.get(f"{BASE}/support"), 403, "permission_denied")
    refused = client.post(f"{BASE}/support/grants", json=grant_body(), headers=csrf_headers(csrf))
    assert_problem(refused, 403, "permission_denied")


# -- lecture seule, générée depuis la table des routes -----------------------------------------------
def test_read_only_refuses_every_write_route_and_leaves_one_proof_per_request(c5: C5) -> None:
    add_grant(c5)
    operator = opened(c5)
    rows = tenant_routes(c5.app)
    unsafe = [r for r in rows if r.method not in SAFE]
    assert len(unsafe) >= 20 and {r.method for r in unsafe} >= {"POST", "PUT", "PATCH", "DELETE"}
    for row in rows:
        before = len(accesses(c5))
        response = call(operator, row)
        assert response.status_code < 500, f"{row.label} : {response.text}"
        if row.method not in SAFE or "/export" in row.path:
            assert_problem(response, 403, "support_read_only")
        elif any(not p.endswith(".view") for p in row.permissions):
            assert_problem(response, 403, "permission_denied")
        new = accesses(c5)[before:]
        assert len(new) == 1, row.label
        assert new[0].user == ACTOR
        assert new[0].after["method"] == row.method
        assert new[0].after["path"].startswith(BASE)
    with c5.world.runtime.acquire(c5.world.company_a) as tenant:
        assert tenant.audit.verify_chain()


@pytest.mark.parametrize("path", ["/invoices/export.csv", "/invoices/export.xlsx"])
def test_exports_need_a_write_grant(c5: C5, path: str) -> None:
    add_grant(c5)
    assert_problem(opened(c5).get(path), 403, "support_read_only")
    add_grant(c5, write=True)
    assert opened(c5).get(path).status_code == 200


def test_an_unreadable_audit_fails_the_request(c5: C5, monkeypatch: pytest.MonkeyPatch) -> None:
    add_grant(c5)
    operator = opened(c5)

    def broken(*_args: Any, **_kwargs: Any) -> None:
        raise RuntimeError("audit indisponible")

    monkeypatch.setattr(PersistentAuditLog, "record", broken)
    assert operator.get("/whoami").status_code == 500


# -- écriture : actions marquées « support », limites --------------------------------------------------
def test_writes_are_marked_support_and_accounts_stay_out_of_reach(c5: C5) -> None:
    add_grant(c5, write=True)
    operator = opened(c5)
    known = len(audit_entries(c5))
    created = operator.send("POST", "/customers", {"name": "Client du support"})
    assert created.status_code == 201, created.text
    profile = operator.get("/company")
    changed = operator.send(
        "PATCH", "/company", {"adresse": "Lubumbashi"}, **{"If-Match": profile.headers["ETag"]}
    )
    assert changed.status_code == 200, changed.text
    new = audit_entries(c5)[known:]
    assert {e.action for e in new} >= {"SUPPORT_ACCESS", "company.update"}
    assert len({e.action for e in new}) >= 3  # dont l'entrée écrite par le module Ventes
    assert {e.user for e in new} == {ACTOR}
    with Session(c5.world.control) as db:
        row = db.scalars(
            select(JournalControle).where(JournalControle.action == "company.update")
        ).one()
        assert row.details["support"] is True
    for path in ("/users", "/support", "/subscription"):
        assert_problem(operator.get(path), 403, "permission_denied")
    off = operator.send("PUT", "/support/switch", {"autorise": True})
    assert_problem(off, 403, "permission_denied")
    assert_problem(operator.send("POST", "/support/grants", grant_body()), 403, "permission_denied")


def test_me_and_navigation_follow_the_grant(c5: C5) -> None:
    grant_id = add_grant(c5)
    operator = opened(c5)
    me = operator.get("/auth/me").json()
    assert me["entreprise"]["slug"] == "acme" and me["role"] == "support"
    assert [c["slug"] for c in me["entreprises"]] == ["acme"]
    assert me["permissions"] and all(p.endswith(".view") for p in me["permissions"])
    assert operator.get("/navigation").status_code == 200
    with Session(c5.world.control) as db:
        row = db.get(OctroiSupport, grant_id)
        assert row is not None
        row.revoque_le = c5.world.clock()
        db.commit()
    me = operator.get("/auth/me").json()
    assert (me["entreprise"], me["role"], me["permissions"], me["entreprises"]) == (
        None, None, [], [],
    )


# -- opérateur sans second facteur, retiré ; utilisateur ordinaire -----------------------------------
def test_an_operator_without_totp_is_refused(c5: C5) -> None:
    add_grant(c5)
    with Session(c5.world.control) as db:
        assert c5.world.services.totp is not None
        c5.world.services.totp.disable(db, c5.operator_id)
        db.commit()
    client = new_client(c5.app)
    csrf = login_ok(client, OPERATOR)
    response = client.post(
        f"{BASE}/auth/company", json={"entreprise": "acme"}, headers=csrf_headers(csrf)
    )
    assert_problem(response, 403, "support_access_denied")


@pytest.mark.parametrize("field", ["operateur_vorpal", "actif"])
def test_removing_the_operator_cuts_the_open_session(c5: C5, field: str) -> None:
    add_grant(c5)
    operator = opened(c5)
    with Session(c5.world.control) as db:
        user = db.get(Utilisateur, c5.operator_id)
        assert user is not None
        setattr(user, field, False)
        db.commit()
    assert operator.get("/whoami").status_code in (401, 403)


def test_a_plain_user_with_a_forged_grant_gets_nothing(c5: C5) -> None:
    with Session(c5.world.control) as db:
        user = create_user(
            db, email="intrus@exemple.cd", nom="Intrus", password=GOOD_PASSWORD, hasher=c5.hasher
        )
        db.commit()
        user_id = user.id
    add_grant(c5, beneficiary=user_id, write=True)
    client = new_client(c5.app)
    csrf = login_ok(client, "intrus@exemple.cd")
    response = client.post(
        f"{BASE}/auth/company", json={"entreprise": "acme"}, headers=csrf_headers(csrf)
    )
    assert_problem(response, 403, "company_forbidden")


# -- isolation ---------------------------------------------------------------------------------------
def test_a_grant_on_one_company_gives_nothing_on_another(c5: C5) -> None:
    grant_id = add_grant(c5, write=True)
    assert_problem(Operator(c5).open("beta"), 403, "support_access_denied")
    client, csrf = owner(c5, OWNER_B)
    listing = client.get(f"{BASE}/support").json()
    assert listing["octrois"] == []
    refused = client.delete(f"{BASE}/support/grants/{grant_id}", headers=csrf_headers(csrf))
    assert_problem(refused, 404, "grant_not_found")
    client.put(f"{BASE}/support/switch", json={"autorise": False}, headers=csrf_headers(csrf))
    assert opened(c5).get("/whoami").json()["slug"] == "acme"  # couper beta ne touche pas acme
    assert [e for e in audit_entries(c5, c5.world.company_b) if e.user == ACTOR] == []


# -- abonnement (C7) ---------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("days_late", "code"), [(2, "subscription_read_only"), (30, "company_suspended")]
)
def test_the_subscription_applies_to_support(c5: C5, days_late: int, code: str) -> None:
    add_grant(c5, write=True)
    with Session(c5.world.control) as db:
        db.add(
            Abonnement(
                entreprise_id=c5.world.company_a,
                statut="actif",
                echeance_le=c5.world.clock().date() - timedelta(days=days_late),
                delai_grace_jours=7,
            )
        )
        db.commit()
    operator = opened(c5)
    assert_problem(operator.send("POST", "/customers", {"name": "X"}), 403, code)


# -- maintenance (C4) --------------------------------------------------------------------------------
def test_maintenance_applies_to_support(c5: C5) -> None:
    add_grant(c5, write=True)
    operator = opened(c5)
    with Session(c5.world.control) as db:
        row = db.get(Entreprise, c5.world.company_a)
        assert row is not None
        row.maintenance = True
        db.commit()
    assert_problem(operator.get("/whoami"), 503, "maintenance")


# -- séparation des tâches (B7) ----------------------------------------------------------------------
def test_support_cannot_touch_separation_of_duties(c5: C5) -> None:
    add_grant(c5, write=True)
    operator = opened(c5)
    body = {"items": [{"operation": "ventes.invoice.cancel", "createur_distinct": False}]}
    assert_problem(operator.send("PUT", "/approval-policies", body), 403, "permission_denied")
    asked = operator.send(
        "POST", "/approvals", {"operation": "ventes.invoice.cancel", "target_id": str(uuid.uuid4())}
    )
    assert_problem(asked, 403, "permission_denied")
