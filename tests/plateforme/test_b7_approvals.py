"""B7 : séparation des tâches (moteur, routes, gardes Ventes, concurrence, isolation, migration).

Vraies sessions et vraies gardes (monde de D2 et D6), base de contrôle SQLite ET PostgreSQL (fixture
``migrated``) : sur PostgreSQL, la consommation concurrente est le vrai compare-and-swap.
"""

from __future__ import annotations

import threading
import typing
import uuid
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal
from typing import Any, cast

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import inspect, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from tests.plateforme import api_world as aw
from tests.plateforme.api_world import ADMIN_A, ADMIN_B, NOBODY_A, World
from tests.plateforme.conftest import FakeClock
from tests.plateforme.d6_world import D6, OWNER_A, OWNER_B, d6  # noqa: F401  (fixture)
from tests.plateforme.d8_flow import full_app, prepare_world
from vorpal.plateforme.api import approval_gate
from vorpal.plateforme.api.schemas.approvals import ApprovalOperation
from vorpal.plateforme.control import migrate
from vorpal.plateforme.control.models import Abonnement, DemandeApprobation, JournalControle
from vorpal.plateforme.security.approvals import (
    OPERATIONS,
    ApprovalError,
    ApprovalService,
    Person,
    Policy,
    Target,
    fingerprint,
    parse_threshold,
)

box = aw.box
strategy = aw.strategy
world = aw.world

API = "/api/v1"
ISSUE, CANCEL, CREDIT = "ventes.invoice.issue", "ventes.invoice.cancel", "ventes.invoice.credit"
PAY_CANCEL = "ventes.payment.cancel"


@dataclass
class User:
    client: TestClient
    csrf: str

    def send(self, method: str, path: str, json: Any = None, **headers: str) -> Any:
        return self.client.request(
            method, API + path, json=json, headers={**aw.csrf_headers(self.csrf), **headers}
        )


@dataclass
class Env:
    world: World
    d6: D6
    admin: User  # administrateur de acme : demandeur et créateur habituel
    owner: User  # propriétaire de acme : deuxième personne
    other: User  # administrateur de beta
    customer: str

    def policy(self, operation: str, *, distinct: bool = False, seuil: str | None = None) -> None:
        item: dict[str, Any] = {"operation": operation, "createur_distinct": distinct}
        if seuil is not None:
            item["seuil"] = {"amount": seuil, "currency": "USD"}
        done = self.owner.send("PUT", "/approval-policies", {"items": [item]})
        assert done.status_code == 200, done.text

    def draft(self, price: str = "100.00", by: User | None = None) -> str:
        body = {
            "id": str(uuid.uuid4()), "customer_id": self.customer, "due_date": "2027-02-28",
            "lines": [{"designation": "P", "quantity": "1", "unit_price_ht": price, "tax_group": "A"}],
        }  # fmt: skip
        made = (by or self.admin).send("POST", "/invoices", body)
        assert made.status_code == 201, made.text
        return str(made.json()["id"])

    def total(self, invoice_id: str) -> Decimal:
        with self.world.runtime.acquire(self.world.company_a) as tenant:
            module: Any = tenant.module("ventes")
            invoice, _ = module.api.get_versioned("invoices", invoice_id)
            return Decimal(invoice.effective_total_ttc.amount)

    def ask(self, operation: str, target: str, payload: Any = None, by: User | None = None) -> Any:
        body = {"operation": operation, "target_id": target, "payload": payload}
        return (by or self.admin).send("POST", "/approvals", body)

    def approved(self, operation: str, target: str, payload: Any = None) -> str:
        asked = self.ask(operation, target, payload)
        assert asked.status_code == 201, asked.text
        done = self.owner.send("POST", f"/approvals/{asked.json()['id']}/approve")
        assert done.status_code == 200, done.text
        return str(done.json()["id"])

    def issue(self, invoice_id: str, by: User | None = None, **headers: str) -> Any:
        return (by or self.admin).send("POST", f"/invoices/{invoice_id}/issue", **headers)

    def status(self, approval_id: str) -> str:
        items = self.admin.send("GET", "/approvals").json()["items"]
        return str(next(i for i in items if i["id"] == approval_id)["status"])


@pytest.fixture
def env(world: World, d6: D6) -> Env:  # noqa: F811
    prepare_world(world)
    app = full_app(world)

    def login(email: str) -> User:
        client = aw.new_client(app)
        return User(client, aw.login_ok(client, email))

    admin = login(ADMIN_A)
    made = admin.send("POST", "/customers", {"id": str(uuid.uuid4()), "name": "Alpha"})
    assert made.status_code == 201, made.text
    return Env(world, d6, admin, login(OWNER_A), login(ADMIN_B), made.json()["partner"]["id"])


def refused(response: Any, code: str, status: int = 403) -> None:
    assert (response.status_code, response.json()["code"]) == (status, code), response.text


def actions(world: World) -> list[str]:
    with Session(world.control) as db:
        stmt = select(JournalControle.action).where(JournalControle.action.like("approval.%"))
        return list(db.scalars(stmt.order_by(JournalControle.id)))


# -- moteur ------------------------------------------------------------------------------------------
def test_threshold_is_strictly_exceeded_and_fails_closed() -> None:
    policy = Policy("achats.approve", seuil=Decimal("100"), devise="USD")
    assert not policy.exceeded(Decimal("100.00"), "USD")
    assert policy.exceeded(Decimal("100.01"), "USD")
    assert policy.exceeded(Decimal("1"), "CDF")
    assert policy.exceeded(None, "USD") and policy.exceeded(Decimal("NaN"), "USD")
    for bad in ("-1", "abc", "NaN", "Infinity", "1e20"):
        with pytest.raises(ApprovalError):
            parse_threshold(bad, "USD")
    with pytest.raises(ApprovalError):
        parse_threshold("1", "EUR")
    assert set(typing.get_args(ApprovalOperation)) == set(OPERATIONS)


def test_achats_approve_is_enforced_by_the_engine(
    env: Env, migrated: Engine, clock: FakeClock
) -> None:
    company = env.world.company_a
    service = ApprovalService(migrated, clock=clock)
    buyer = Person(env.d6.ids[OWNER_A], OWNER_A)
    boss_id = env.d6.ids["peer_a@exemple.cd"]
    boss = Person(boss_id, "peer_a@exemple.cd")
    service.set_policies(company, buyer.id, [Policy("achats.approve", True, Decimal("500"), "USD")])
    target = Target("po-1", 1, fingerprint(None), Decimal("900"), "USD")

    def check(actor: Person, creator: str | None) -> str | None:
        return service.check(
            company, "achats.approve", target, actor, creator, approver_allowed=lambda _u: True
        )

    with pytest.raises(ApprovalError) as same:
        check(buyer, OWNER_A)
    assert same.value.code == "self_approval_forbidden"
    with pytest.raises(ApprovalError) as needed:
        check(buyer, "tiers@exemple.cd")
    assert needed.value.code == "approval_required"
    asked = service.request(company, "achats.approve", target, buyer, "tiers@exemple.cd")
    service.decide(company, asked.id, boss, approve=True)
    assert check(buyer, "tiers@exemple.cd") == asked.id
    with pytest.raises(ApprovalError):
        check(buyer, "tiers@exemple.cd")  # usage unique
    refused(env.ask("achats.approve", "po-1", by=env.owner), "approval_operation_unavailable", 422)


# -- comportement par défaut -------------------------------------------------------------------------
def test_disabled_policies_change_nothing(env: Env) -> None:
    listed = env.owner.send("GET", "/approval-policies").json()["items"]
    assert [p["operation"] for p in listed] == list(OPERATIONS)
    assert not any(p["createur_distinct"] or p["seuil"] for p in listed)
    assert env.issue(env.draft("999999.00")).status_code == 200
    assert actions(env.world) == []


# -- créateur distinct --------------------------------------------------------------------------------
def test_creator_cannot_validate_but_another_person_can(env: Env) -> None:
    env.policy(ISSUE, distinct=True)
    invoice = env.draft()
    refused(env.issue(invoice), "self_approval_forbidden")
    refused(env.ask(ISSUE, invoice), "self_approval_forbidden")
    assert env.issue(invoice, by=env.owner).status_code == 200


def test_creator_cannot_approve_someone_elses_request(env: Env) -> None:
    env.policy(ISSUE, distinct=True, seuil="1")
    invoice = env.draft()  # créée par admin
    asked = env.ask(ISSUE, invoice, by=env.owner)
    assert asked.status_code == 201, asked.text
    ident = asked.json()["id"]
    refused(env.admin.send("POST", f"/approvals/{ident}/approve"), "self_approval_forbidden")
    refused(env.owner.send("POST", f"/approvals/{ident}/approve"), "self_approval_forbidden")


def test_unknown_creator_requires_an_approval(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    env.policy(ISSUE, distinct=True)
    invoice = env.draft()
    # L'audit est en ajout seul : on simule une facture sans trace de création (données importées).
    monkeypatch.setattr(approval_gate, "_INVOICE_CREATED", ("AUCUNE",))
    refused(env.issue(invoice), "approval_required")
    env.approved(ISSUE, invoice)
    assert env.issue(invoice).status_code == 200


# -- seuils et cycle d'une demande ---------------------------------------------------------------------
def test_threshold_equal_passes_and_one_cent_over_needs_a_second_person(env: Env) -> None:
    equal, over = env.draft(), env.draft()
    total = env.total(equal)
    env.policy(ISSUE, seuil=str(total))
    assert env.issue(equal).status_code == 200
    env.policy(ISSUE, seuil=str(total - Decimal("0.01")))
    refused(env.issue(over), "approval_required")
    ident = env.approved(ISSUE, over)
    assert env.issue(over).status_code == 200
    assert env.status(ident) == "consommee"
    assert actions(env.world)[-3:] == ["approval.request", "approval.approve", "approval.consume"]


def test_other_currency_needs_approval(env: Env) -> None:
    done = env.owner.send(
        "PUT", "/approval-policies",
        {"items": [{"operation": ISSUE, "seuil": {"amount": "1000000", "currency": "CDF"}}]},
    )  # fmt: skip
    assert done.status_code == 200
    refused(env.issue(env.draft("1.00")), "approval_required")


def test_requester_cannot_approve_and_outsiders_cannot_either(env: Env) -> None:
    env.policy(ISSUE, seuil="1")
    ident = env.ask(ISSUE, env.draft()).json()["id"]
    refused(env.admin.send("POST", f"/approvals/{ident}/approve"), "self_approval_forbidden")
    refused(env.admin.send("POST", f"/approvals/{ident}/reject"), "self_approval_forbidden")
    refused(env.owner.send("POST", f"/approvals/{ident}/cancel"), "permission_denied")
    client = aw.new_client(cast("FastAPI", env.admin.client.app))
    nobody = User(client, aw.login_ok(client, NOBODY_A))
    refused(nobody.send("POST", f"/approvals/{ident}/approve"), "permission_denied")
    refused(env.ask(ISSUE, "x", by=nobody), "permission_denied")
    refused(nobody.send("GET", "/approval-policies"), "permission_denied")
    refused(nobody.send("PUT", "/approval-policies", {"items": [{"operation": ISSUE}]}), "permission_denied")
    assert nobody.send("GET", "/approvals").json()["items"] == []


def test_rejected_cancelled_and_expired_requests_are_useless(env: Env, clock: FakeClock) -> None:
    env.policy(ISSUE, seuil="1")
    invoice = env.draft()
    first = env.ask(ISSUE, invoice).json()["id"]
    assert env.ask(ISSUE, invoice).json()["id"] == first  # pas de doublon actif
    assert env.owner.send("POST", f"/approvals/{first}/reject").json()["status"] == "rejetee"
    refused(env.owner.send("POST", f"/approvals/{first}/approve"), "approval_not_pending", 409)
    refused(env.issue(invoice), "approval_required")
    second = env.ask(ISSUE, invoice).json()["id"]
    assert env.admin.send("POST", f"/approvals/{second}/cancel").json()["status"] == "annulee"
    refused(env.issue(invoice), "approval_required")
    third = env.approved(ISSUE, invoice)
    clock.advance(seconds=int(timedelta(hours=72).total_seconds()))
    env.admin = _relogin(env, ADMIN_A)
    env.owner = _relogin(env, OWNER_A)
    assert env.status(third) == "expiree"
    refused(env.issue(invoice), "approval_required")


def _relogin(env: Env, email: str) -> User:
    client = aw.new_client(cast("FastAPI", env.other.client.app))
    return User(client, aw.login_ok(client, email))


def test_body_and_target_are_bound_to_the_approval(env: Env) -> None:
    invoice = env.draft()
    assert env.issue(invoice).status_code == 200
    env.policy(CANCEL, seuil="1")
    ident = env.approved(CANCEL, invoice, {"reason": "Erreur"})
    changed = env.admin.send("POST", f"/invoices/{invoice}/cancel", {"reason": "Autre motif"})
    refused(changed, "approval_required")
    other = env.draft()
    assert env.issue(other).status_code == 200
    refused(env.admin.send("POST", f"/invoices/{other}/cancel", {"reason": "Erreur"}), "approval_required")
    assert env.status(ident) == "approuvee"
    done = env.admin.send("POST", f"/invoices/{invoice}/cancel", {"reason": "Erreur"})
    assert done.status_code == 200, done.text


def test_new_version_of_the_target_voids_the_approval(env: Env, migrated: Engine) -> None:
    env.policy(ISSUE, seuil="1")
    invoice = env.draft()
    ident = env.approved(ISSUE, invoice)
    with Session(migrated) as db:  # la demande porte sur une autre version que la version courante
        row = db.get(DemandeApprobation, ident)
        assert row is not None
        row.cible_version += 1
        db.commit()
    refused(env.issue(invoice), "approval_required")


def test_failed_operation_gives_the_approval_back(env: Env) -> None:
    env.policy(CREDIT, seuil="1")
    invoice = env.draft()  # un brouillon ne peut pas recevoir d'avoir : l'opération échouera
    payload = {"reason": "Retour"}
    ident = env.approved(CREDIT, invoice, payload)
    failed = env.admin.send(
        "POST", f"/invoices/{invoice}/credit-notes", payload, **{"Idempotency-Key": "k-fail"}
    )
    assert failed.status_code >= 400 and failed.json()["code"] != "approval_required", failed.text
    assert env.status(ident) == "approuvee"
    assert actions(env.world)[-2:] == ["approval.consume", "approval.release"]


def test_idempotent_replay_does_not_consume_twice(env: Env) -> None:
    invoice = env.draft()
    assert env.issue(invoice).status_code == 200
    env.policy(CREDIT, seuil="1")
    payload = {"reason": "Retour"}
    env.approved(CREDIT, invoice, payload)
    path = f"/invoices/{invoice}/credit-notes"
    first = env.admin.send("POST", path, payload, **{"Idempotency-Key": "k-1"})
    again = env.admin.send("POST", path, payload, **{"Idempotency-Key": "k-1"})
    assert (first.status_code, again.status_code) == (201, 201), first.text
    assert again.headers["Idempotent-Replayed"] == "true" and again.json() == first.json()
    assert actions(env.world).count("approval.consume") == 1
    second = env.admin.send("POST", path, payload, **{"Idempotency-Key": "k-2"})
    refused(second, "approval_required")


def test_payment_cancellation_is_guarded(env: Env) -> None:
    ident = str(uuid.uuid4())
    made = env.admin.send(
        "POST", "/payments",
        {"id": ident, "customer_id": env.customer, "amount": "50.00", "currency": "USD", "method": "CASH"},
        **{"Idempotency-Key": "pay-1"},
    )  # fmt: skip
    assert made.status_code == 201, made.text
    etag = made.headers["ETag"]
    env.policy(PAY_CANCEL, distinct=True)
    path = f"/payments/{ident}/cancel"
    refused(env.admin.send("POST", path, **{"If-Match": etag}), "self_approval_forbidden")
    done = env.owner.send("POST", path, **{"If-Match": etag})
    assert done.status_code == 200, done.text


def test_approver_who_lost_the_permission_no_longer_counts(env: Env) -> None:
    env.policy(ISSUE, seuil="1")
    invoice = env.draft()
    env.approved(ISSUE, invoice)
    with Session(env.world.control) as db:
        db.execute(
            text("UPDATE appartenances SET actif = false WHERE utilisateur_id = :u"),
            {"u": env.d6.ids[OWNER_A]},
        )
        db.commit()
    refused(env.issue(invoice), "approval_required")


# -- isolation, abonnement, concurrence, journal, migration ----------------------------------------------
def test_companies_are_isolated(env: Env) -> None:
    env.policy(ISSUE, seuil="1")
    invoice = env.draft()
    ident = env.ask(ISSUE, invoice).json()["id"]
    assert env.other.send("GET", "/approvals").json()["items"] == []
    for action in ("approve", "reject", "cancel"):
        refused(env.other.send("POST", f"/approvals/{ident}/{action}"), "approval_not_found", 404)
    assert env.ask(ISSUE, invoice, by=env.other).status_code == 404
    client = aw.new_client(cast("FastAPI", env.other.client.app))
    owner_b = User(client, aw.login_ok(client, OWNER_B))
    listed = owner_b.send("GET", "/approval-policies").json()["items"]
    assert not any(p["seuil"] for p in listed)
    anonymous = aw.new_client(cast("FastAPI", env.other.client.app))
    for path in ("/approvals", "/approval-policies"):
        refused(anonymous.get(API + path), "session_required", 401)


def test_read_only_subscription_refuses_writes(env: Env, clock: FakeClock) -> None:
    env.policy(ISSUE, seuil="1")
    invoice = env.draft()
    with Session(env.world.control) as db:
        db.add(Abonnement(entreprise_id=env.world.company_a, statut="grace",
                          echeance_le=clock().date() - timedelta(days=1), delai_grace_jours=30))  # fmt: skip
        db.commit()
    env.world.services.subscription_gate.invalidate(env.world.company_a)  # cache de 30 s (C7)
    assert env.admin.send("GET", "/approvals").status_code == 200
    blocked = env.ask(ISSUE, invoice)
    assert blocked.status_code == 403 and blocked.json()["code"].startswith("subscription"), blocked.text
    assert env.owner.send("PUT", "/approval-policies", {"items": [{"operation": ISSUE}]}).status_code == 403


def test_one_approval_is_consumed_once_under_concurrency(
    env: Env, migrated: Engine, clock: FakeClock
) -> None:
    company = env.world.company_a
    service = ApprovalService(migrated, clock=clock)
    asker = Person(env.d6.ids[OWNER_A], OWNER_A)
    boss = Person(env.d6.ids["peer_a@exemple.cd"], "peer_a@exemple.cd")
    service.set_policies(company, asker.id, [Policy("achats.approve", seuil=Decimal("1"), devise="USD")])
    target = Target("po-9", 1, fingerprint(None), Decimal("2"), "USD")
    ident = service.request(company, "achats.approve", target, asker, None).id
    service.decide(company, ident, boss, approve=True)
    barrier, results = threading.Barrier(6), []

    def run() -> None:
        barrier.wait(10)
        try:
            results.append(
                service.check(
                    company, "achats.approve", target, asker, None, approver_allowed=lambda _u: True
                )
            )
        except ApprovalError as exc:
            results.append(exc.code)

    threads = [threading.Thread(target=run) for _ in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
    assert sorted(results, key=str) == sorted([ident] + ["approval_required"] * 5, key=str)


def test_policy_change_is_audited_with_old_and_new_state(env: Env) -> None:
    env.policy(ISSUE, seuil="10")
    env.policy(ISSUE, seuil="10")  # sans changement : pas de trace
    env.policy(ISSUE, distinct=True)
    with Session(env.world.control) as db:
        rows = list(db.scalars(select(JournalControle).where(
            JournalControle.action == "approval.policy.update").order_by(JournalControle.id)))  # fmt: skip
    assert len(rows) == 2
    assert rows[1].details["avant"]["seuil"] == {"amount": "10", "currency": "USD"}
    assert rows[1].details["apres"] == {"operation": ISSUE, "createur_distinct": True, "seuil": None}
    bad = env.owner.send("PUT", "/approval-policies", {"items": [
        {"operation": ISSUE, "seuil": {"amount": "-1", "currency": "USD"}}]})  # fmt: skip
    refused(bad, "invalid_threshold", 422)


def test_control_migration_up_and_down(engine: Engine) -> None:
    migrate.upgrade(engine, "0007")
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO entreprises (id, slug, nom) VALUES ('e1', 'ancienne', 'A')"))
    migrate.upgrade(engine, "0008")
    tables = {"politiques_approbation", "demandes_approbation"}
    assert tables <= set(inspect(engine).get_table_names())
    migrate.downgrade(engine, "0007")
    assert not tables & set(inspect(engine).get_table_names())
    with engine.connect() as conn:
        assert conn.execute(text("SELECT slug FROM entreprises")).scalar_one() == "ancienne"
    migrate.upgrade(engine)
    assert migrate.current_revision(engine) == "0009"
