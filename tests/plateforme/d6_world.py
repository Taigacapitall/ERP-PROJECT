"""Monde d'essai de la brique D6 : le monde de D2 (acme, beta) complété.

Pour chaque entreprise : les rôles par défaut COPIÉS (comme le fait le provisionnement C2),
un propriétaire et un membre « comptable » (cible des écritures). Les membres du monde de D2
(``ADMIN_A``, ``READER_A``, ``MULTI``...) gardent leurs rôles par défaut.

La fixture ``d6`` s'importe dans le module de test avec ``world``, ``box`` et ``strategy`` de
``api_world`` (voir test_d6_users.py).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from tests.plateforme.api_world import World, build_app, login_ok, new_client
from tests.plateforme.conftest import GOOD_PASSWORD
from vorpal.plateforme.api.routes import company, users
from vorpal.plateforme.catalog import load_catalog
from vorpal.plateforme.control.models import Appartenance, JournalControle, Utilisateur
from vorpal.plateforme.control.users import create_user
from vorpal.plateforme.security.passwords import PasswordService
from vorpal.plateforme.security.rbac import (
    install_default_roles,
    known_permissions,
    load_default_roles,
)

OWNER_A = "owner_a@exemple.cd"  # propriétaire de acme (rôle copié de l'entreprise)
OWNER_B = "owner_b@exemple.cd"
PEER_A = "peer_a@exemple.cd"  # comptable de acme : cible des écritures
PEER_B = "peer_b@exemple.cd"
USERS = "/api/v1/users"
ROLES = "/api/v1/roles"
COMPANY = "/api/v1/company"
NOW = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)


@dataclass
class D6:
    world: World
    roles_a: dict[str, str]  # code -> identifiant du rôle COPIÉ de acme
    roles_b: dict[str, str]
    ids: dict[str, str]  # e-mail -> identifiant d'utilisateur


def uid(d6: D6, email: str) -> str:
    return d6.ids[email]


@pytest.fixture
def d6(world: World, hasher: PasswordService) -> D6:
    defaults = load_default_roles(known_permissions(load_catalog()))
    with Session(world.control) as db:
        roles_a = {c: r.id for c, r in install_default_roles(db, defaults, world.company_a).items()}
        roles_b = {c: r.id for c, r in install_default_roles(db, defaults, world.company_b).items()}

        def add(email: str, company_id: str, role_id: str) -> None:
            user = create_user(
                db, email=email, nom=email.split("@")[0], password=GOOD_PASSWORD, hasher=hasher
            )
            db.add(Appartenance(utilisateur_id=user.id, entreprise_id=company_id, role_id=role_id))

        add(OWNER_A, world.company_a, roles_a["proprietaire"])
        add(OWNER_B, world.company_b, roles_b["proprietaire"])
        add(PEER_A, world.company_a, roles_a["comptable"])
        add(PEER_B, world.company_b, roles_b["comptable"])
        db.commit()
        ids = {u.email: u.id for u in db.scalars(select(Utilisateur))}
    return D6(world, roles_a, roles_b, ids)


def build(world: World) -> FastAPI:
    """Application protégée de D2 + les routeurs de D6."""
    return build_app(world, company.router, users.router)


def logged_in(app: FastAPI, email: str, **extra: Any) -> tuple[TestClient, str]:
    client = new_client(app)
    return client, login_ok(client, email, **extra)


def journal(world: World, action: str | None = None) -> list[Any]:
    with Session(world.control) as db:
        stmt = select(JournalControle).order_by(JournalControle.id)
        if action is not None:
            stmt = stmt.where(JournalControle.action == action)
        return list(db.scalars(stmt))


def table_text(world: World, model: Any) -> str:
    """Contenu d'une table de contrôle en texte (pour prouver l'ABSENCE d'un secret)."""
    with Session(world.control) as db:
        rows = db.scalars(select(model)).all()
        return repr([{c.name: getattr(r, c.name) for c in model.__table__.columns} for r in rows])


def tenant_audit_text(world: World, entreprise_id: str) -> str:
    """Audit chaîné (G1) de l'entreprise, en texte ; vérifie aussi l'intégrité de la chaîne."""
    with world.runtime.acquire(entreprise_id) as tenant:
        assert tenant.audit.verify_chain()
        with tenant.engine.connect() as conn:
            rows = conn.execute(text("SELECT * FROM plateforme_audit")).all()
    return repr([tuple(r) for r in rows])


def set_membership(
    world: World, email_id: str, entreprise_id: str, *, actif: bool, role_id: str | None = None
) -> None:
    """Remet une appartenance dans un état connu (version 1)."""
    with Session(world.control) as db:
        link = db.scalar(
            select(Appartenance).where(
                Appartenance.utilisateur_id == email_id, Appartenance.entreprise_id == entreprise_id
            )
        )
        assert link is not None
        link.actif, link.version = actif, 1
        if role_id is not None:
            link.role_id = role_id
        db.commit()
