#!/usr/bin/env python3
"""Données de DÉVELOPPEMENT : deux entreprises et des utilisateurs couvrant chaque cas d'authentification (E2).

Tout passe par les vrais services (``TenantProvisioner``, ``create_user``, ``TotpService``, rôles par défaut).
Idempotent : relancé, il ramène chaque compte de développement à son état d'origine (mot de passe, mot de
passe temporaire, facteur TOTP, compte désactivé, compteurs de blocage). Les mots de passe ci-dessous n'existent
que dans ce script et ne servent à aucun chemin de production.

SÛRETÉ : le script refuse de tourner contre une base de contrôle qui ne porte pas le marqueur de développement
(commentaire de base ``vorpal:development``). La première fois, ``--init-dev-database`` pose ce marqueur, mais
seulement sur une base dont le nom se termine par ``_dev`` ou ``_e2e``.

    export VORPAL_MASTER_KEY="$(python -c 'from vorpal.plateforme.security.secrets import generate_master_key as g; print(g("dev"))')"
    export VORPAL_CONTROL_DATABASE_URL=postgresql://vorpal:vorpal_dev@127.0.0.1:5432/vorpal_dev
    export VORPAL_ADMIN_DATABASE_URL=$VORPAL_CONTROL_DATABASE_URL
    python scripts/dev_seed.py --init-dev-database [--credentials-file identifiants.json]
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine, delete, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from vorpal.core.errors import VorpalError
from vorpal.plateforme.api.bootstrap import (
    ADMIN_URL_VARIABLE,
    CONTROL_URL_VARIABLE,
    normalize_database_url,
    require_setting,
)
from vorpal.plateforme.catalog import CatalogEntry, load_catalog
from vorpal.plateforme.control import migrate
from vorpal.plateforme.control.models import (
    Appartenance,
    CodeSecours,
    Entreprise,
    FacteurTotp,
    Role,
    SeauDebit,
    TentativeConnexion,
    Utilisateur,
)
from vorpal.plateforme.control.users import (
    change_password,
    create_user,
    create_user_with_temporary_password,
    deactivate_user,
    normalize_email,
    reactivate_user,
    reset_password,
)
from vorpal.plateforme.security.clock import utc_now
from vorpal.plateforme.security.passwords import PasswordService
from vorpal.plateforme.security.secrets import KeyRing, SecretBox
from vorpal.plateforme.security.totp import TotpService, totp_code
from vorpal.plateforme.tenancy.provisioner import TenantProvisioner
from vorpal.plateforme.tenancy.strategy import PostgresDedicatedStrategy, TenantStrategy
from vorpal.plateforme.tenancy.subscription_service import SubscriptionService

DEV_MARKER = "vorpal:development"
_DEV_DATABASE_NAME = re.compile(r"^[a-z0-9_]*_(dev|e2e)$")

# Identifiants de développement UNIQUEMENT (valeur sans aucune valeur de sécurité).
DEV_PASSWORD = "Vorpal-Dev-2026!x"
DOMAIN = "dev.vorpal.test"


class SeedError(VorpalError):
    """Le script refuse de continuer (base non marquée, rôle introuvable...)."""


@dataclass(frozen=True)
class DevCompany:
    slug: str
    nom: str
    # E3 : modules activés pour CETTE entreprise ; ``None`` = ceux de l'option --modules, sinon tous (défaut d'E2).
    modules: tuple[str, ...] | None = None


@dataclass(frozen=True)
class DevUser:
    """Un compte de développement. ``key`` sert de nom de test et de partie locale de l'adresse."""

    key: str
    nom: str
    memberships: tuple[tuple[str, str], ...] = ()  # (slug d'entreprise, code de rôle)
    temporary_password: bool = False
    active: bool = True
    totp: bool = False

    @property
    def email(self) -> str:
        return normalize_email(f"{self.key}@{DOMAIN}")


COMPANIES: tuple[DevCompany, ...] = (
    DevCompany("acme", "Acme Logistique"),
    DevCompany("beta", "Beta Services"),
    # E3 : entreprise SANS Ventes (module absent = entrée absente). Seul le Stock y apparaît (I2).
    DevCompany("gamma", "Gamma Négoce", modules=("stock",)),
)

# Chaque cas de test d'authentification a SON compte : aucun test ne dépend de l'ordre ni d'un autre test.
# Le propriétaire (créé par le provisionnement) a un rôle qui EXIGE la double authentification : sans
# facteur, sa connexion donne ``must_enroll_2fa`` (l'enrôlement arrive en P4).
USERS: tuple[DevUser, ...] = (
    DevUser("proprietaire-acme", "Propriétaire Acme", (("acme", "proprietaire"),)),
    DevUser("proprietaire-beta", "Propriétaire Beta", (("beta", "proprietaire"),)),
    DevUser("admin", "Administrateur Acme", (("acme", "administrateur"),)),
    DevUser("lecteur", "Lecteur Acme", (("acme", "lecteur"),)),
    DevUser("rechargement", "Rechargement", (("acme", "lecteur"),)),
    DevUser("deconnexion", "Déconnexion", (("acme", "lecteur"),)),
    DevUser("expiration", "Expiration", (("acme", "lecteur"),)),
    DevUser("expiration-action", "Expiration en cours d'action", (("acme", "lecteur"), ("beta", "lecteur"))),
    DevUser("entree", "Envoi par Entrée", (("acme", "lecteur"),)),
    DevUser("suite", "Chemin retrouvé", (("acme", "lecteur"),)),
    DevUser("blocage", "Blocage", (("acme", "lecteur"),)),
    DevUser("multi", "Deux entreprises", (("acme", "lecteur"), ("beta", "administrateur"))),
    DevUser("temporaire", "Mot de passe temporaire", (("acme", "lecteur"),), temporary_password=True),
    DevUser("totp-valide", "Second facteur valide", (("acme", "administrateur"),), totp=True),
    DevUser("totp-invalide", "Second facteur invalide", (("acme", "administrateur"),), totp=True),
    DevUser("desactive", "Compte désactivé", (("acme", "lecteur"),), active=False),
    DevUser("sans-entreprise", "Sans entreprise"),
    # -- E3 : propriétaire de l'entreprise sans Ventes (exigé par le provisionnement, comme pour les autres) ---
    DevUser("proprietaire-gamma", "Propriétaire Gamma", (("gamma", "proprietaire"),)),
    # -- E3 : un compte par parcours de la coquille (aucune dépendance d'ordre entre tests) ------------------------
    DevUser("coq-api-ventes", "Contrat navigation Ventes", (("acme", "administrateur"),)),
    DevUser("coq-api-sans-ventes", "Contrat navigation sans Ventes", (("gamma", "administrateur"),)),
    DevUser("coq-api-acheteur", "Contrat navigation Acheteur", (("acme", "acheteur"),)),
    DevUser("coq-accueil", "Coquille accueil", (("acme", "administrateur"),)),
    DevUser("coq-titre", "Coquille titre", (("acme", "administrateur"),)),
    DevUser("coq-bascule", "Coquille changement d'entreprise", (("acme", "administrateur"), ("gamma", "comptable"))),
    DevUser("coq-onglets", "Coquille deux onglets", (("acme", "lecteur"), ("beta", "administrateur"))),
    DevUser("coq-clavier", "Coquille clavier", (("acme", "lecteur"), ("beta", "administrateur"))),
    DevUser("coq-etroit", "Coquille écran étroit", (("acme", "lecteur"),)),
    DevUser("coq-hors-ligne", "Coquille hors ligne", (("acme", "lecteur"),)),
    DevUser("coq-expiration", "Coquille expiration", (("acme", "lecteur"),)),
    DevUser("coq-deconnexion", "Coquille déconnexion", (("acme", "lecteur"),)),
    DevUser("coq-langue", "Coquille langue", (("acme", "lecteur"),)),
    # -- E4d : un compte par parcours Ventes (Beta reste sans données : état « liste vide ») -----------------------
    DevUser("stock-parcours", "Stock parcours", (("acme", "administrateur"),)),
    # -- H4 : parcours d'import (complet avec reprise, puis clavier et accessibilité) ----------------------------------
    DevUser("import-parcours", "Import parcours", (("acme", "administrateur"),)),
    DevUser("import-clavier", "Import clavier", (("acme", "administrateur"),)),
    DevUser("ventes-j1", "Ventes parcours J1", (("acme", "administrateur"),)),
    DevUser("ventes-liste", "Ventes liste", (("acme", "administrateur"),)),
    DevUser("ventes-iso", "Ventes isolation", (("acme", "administrateur"), ("beta", "administrateur"))),
    DevUser("ventes-clavier", "Ventes clavier", (("acme", "administrateur"),)),
    DevUser("ventes-vide", "Ventes liste vide", (("beta", "administrateur"),)),
    DevUser("ventes-lecture", "Ventes lecture seule", (("beta", "administrateur"),)),
    DevUser("ventes-en", "Ventes anglais", (("acme", "administrateur"),)),
)


# -- marqueur de développement ----------------------------------------------------------------------------
def read_marker(engine: Engine) -> str | None:
    """Commentaire de la base de contrôle (PostgreSQL) ; ``None`` ailleurs ou s'il est absent."""
    if engine.dialect.name != "postgresql":
        return None
    sql = text(
        "SELECT shobj_description(oid, 'pg_database') FROM pg_database WHERE datname = current_database()"
    )
    with engine.connect() as conn:
        value = conn.execute(sql).scalar()
    return None if value is None else str(value)


def database_name(engine: Engine) -> str:
    return engine.url.database or ""


def init_marker(engine: Engine) -> None:
    """Pose le marqueur sur une base de développement nommée ``*_dev`` ou ``*_e2e`` (jamais sur une autre)."""
    name = database_name(engine)
    if engine.dialect.name != "postgresql" or not _DEV_DATABASE_NAME.fullmatch(name):
        raise SeedError(
            "--init-dev-database n'accepte qu'une base PostgreSQL dont le nom se termine par _dev ou _e2e."
        )
    quoted = engine.dialect.identifier_preparer.quote(name)
    with engine.begin() as conn:
        conn.execute(text(f"COMMENT ON DATABASE {quoted} IS '{DEV_MARKER}'"))


def assert_development_database(engine: Engine) -> None:
    if read_marker(engine) != DEV_MARKER:
        raise SeedError(
            "Cette base ne porte pas le marqueur de développement : refus de la modifier. "
            "Sur une base de développement (nom en _dev ou _e2e), relancer avec --init-dev-database."
        )


# -- état de sécurité -------------------------------------------------------------------------------------
def reset_security_state(db: Session) -> None:
    """Efface l'historique de connexion et les seaux de débit : un blocage d'un essai précédent disparaît."""
    db.execute(delete(TentativeConnexion))
    db.execute(delete(SeauDebit))


def reset_subscriptions(control: Engine, company_ids: dict[str, str], clock: Callable[[], datetime]) -> None:
    """E4d : un parcours interrompu peut laisser une entreprise de développement en lecture seule."""
    service = SubscriptionService(control, clock=clock)
    for entreprise_id in company_ids.values():
        state = service.read(entreprise_id)
        if state is not None and state.statut != "actif":
            service.update(
                entreprise_id, operateur="dev_seed", motif="remise à zéro", statut="actif", echeance=None
            )


def _activate_dgi(control: Engine, slug: str) -> None:
    with Session(control) as db:
        company = db.scalars(select(Entreprise).where(Entreprise.slug == slug)).one()
        if "dgi" not in (company.modules_actifs or []):
            company.modules_actifs = [*(company.modules_actifs or []), "dgi"]
            db.commit()


# -- comptes ----------------------------------------------------------------------------------------------
def _role_id(db: Session, entreprise_id: str, code: str) -> str:
    role = db.scalar(select(Role).where(Role.entreprise_id == entreprise_id, Role.code == code))
    if role is None:
        raise SeedError(f"Rôle introuvable dans l'entreprise : {code}.")
    return role.id


def _ensure_memberships(db: Session, user: Utilisateur, spec: DevUser, company_ids: dict[str, str]) -> None:
    for slug, code in spec.memberships:
        entreprise_id = company_ids[slug]
        role_id = _role_id(db, entreprise_id, code)
        link = db.scalar(
            select(Appartenance).where(
                Appartenance.utilisateur_id == user.id, Appartenance.entreprise_id == entreprise_id
            )
        )
        if link is None:
            db.add(Appartenance(utilisateur_id=user.id, entreprise_id=entreprise_id, role_id=role_id))
        else:
            link.role_id = role_id
            link.actif = True
    db.flush()


def _ensure_user(
    db: Session, spec: DevUser, hasher: PasswordService, company_ids: dict[str, str], now: datetime
) -> tuple[Utilisateur, str]:
    """Crée ou remet le compte dans son état d'origine ; renvoie l'utilisateur et son mot de passe."""
    user = db.scalar(select(Utilisateur).where(Utilisateur.email == spec.email))
    password = DEV_PASSWORD
    if user is None:
        if spec.temporary_password:
            user, password = create_user_with_temporary_password(db, email=spec.email, nom=spec.nom, hasher=hasher)
        else:
            user = create_user(db, email=spec.email, nom=spec.nom, password=DEV_PASSWORD, hasher=hasher)
    elif spec.temporary_password:
        password = reset_password(db, user.id, hasher=hasher, now=now)
    else:
        change_password(db, user.id, DEV_PASSWORD, hasher=hasher, now=now)
    _ensure_memberships(db, user, spec, company_ids)
    if spec.active and not user.actif:
        reactivate_user(db, user.id, now=now)
    if not spec.active and user.actif:
        deactivate_user(db, user.id, now=now)
    return user, password


def _enroll_totp(db: Session, totp: TotpService, user: Utilisateur, now: datetime) -> str:
    """Active un facteur TOTP au secret neuf (le secret est renvoyé : il n'est lisible nulle part ailleurs)."""
    factor = db.get(FacteurTotp, user.id)
    if factor is not None:
        db.execute(delete(CodeSecours).where(CodeSecours.utilisateur_id == user.id))
        db.delete(factor)
        db.flush()
    enrollment = totp.begin_enrollment(db, user)
    totp.confirm_enrollment(db, user.id, totp_code(enrollment.secret, now))
    fresh = db.get(FacteurTotp, user.id)
    if fresh is not None:
        fresh.derniere_etape = 0  # développement : le premier code valide de la minute en cours est accepté
    db.flush()
    return enrollment.secret


# -- orchestration ----------------------------------------------------------------------------------------
@dataclass
class SeedReport:
    credentials: dict[str, Any]

    def lines(self) -> list[str]:
        out = [f"Mot de passe de développement : {DEV_PASSWORD}", ""]
        for info in self.credentials["users"].values():
            extra = []
            if info["password"] != DEV_PASSWORD:
                extra.append(f"mot de passe temporaire : {info['password']}")
            if info["totp_secret"]:
                extra.append(f"secret TOTP : {info['totp_secret']}")
            if not info["active"]:
                extra.append("compte désactivé")
            out.append(f"  {info['email']:<42} {'; '.join(extra)}")
        return out


def seed(
    control: Engine,
    strategy: TenantStrategy,
    box: SecretBox,
    hasher: PasswordService,
    *,
    entries: list[CatalogEntry] | None = None,
    modules: Sequence[str] | None = None,
    clock: Callable[[], datetime] = utc_now,
) -> SeedReport:
    """Provisionne les entreprises puis remet chaque compte de développement dans son état d'origine."""
    catalog = entries if entries is not None else load_catalog()
    provisioner = TenantProvisioner(control, strategy, box, hasher, catalog, clock=clock)
    for company in COMPANIES:
        owner = next(u for u in USERS if u.key == f"proprietaire-{company.slug}")
        provisioner.provision_new(
            company.slug,
            company.nom,
            admin_email=owner.email,
            admin_nom=owner.nom,
            modules=modules if company.modules is None else company.modules,
        )
    if modules is None:
        _activate_dgi(control, "acme")  # I4 : activation manuelle ; acme sert aux parcours du simulateur
    totp = TotpService(box, clock=clock)
    users: dict[str, Any] = {}
    now = clock()
    with Session(control) as db:
        company_ids = {
            c.slug: db.scalars(select(Entreprise.id).where(Entreprise.slug == c.slug)).one()
            for c in COMPANIES
        }
        for spec in USERS:
            user, password = _ensure_user(db, spec, hasher, company_ids, now)
            secret = _enroll_totp(db, totp, user, now) if spec.totp else None
            users[spec.key] = {
                "email": spec.email,
                "password": password,
                "totp_secret": secret,
                "active": spec.active,
                "companies": [slug for slug, _ in spec.memberships],
            }
        reset_security_state(db)
        db.commit()
    reset_subscriptions(control, company_ids, clock)
    return SeedReport(
        {"password": DEV_PASSWORD, "companies": {c.slug: c.nom for c in COMPANIES}, "users": users}
    )


# -- ligne de commande ------------------------------------------------------------------------------------
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--control-url", help=f"défaut : ${CONTROL_URL_VARIABLE}")
    parser.add_argument("--admin-url", help=f"défaut : ${ADMIN_URL_VARIABLE}")
    parser.add_argument("--init-dev-database", action="store_true", help="pose le marqueur sur une base *_dev / *_e2e")
    parser.add_argument("--credentials-file", type=Path, help="écrit les identifiants (JSON, secrets TOTP compris)")
    parser.add_argument("--modules", help="modules à activer, séparés par des virgules (défaut : tous)")
    args = parser.parse_args(argv)

    env = os.environ
    control_url = args.control_url or require_setting(env, CONTROL_URL_VARIABLE)
    admin_url = args.admin_url or require_setting(env, ADMIN_URL_VARIABLE)
    control = create_engine(normalize_database_url(control_url))
    try:
        if args.init_dev_database:
            init_marker(control)
        assert_development_database(control)
        migrate.upgrade(control)
        modules = [m for m in args.modules.split(",") if m] if args.modules else None
        report = seed(
            control,
            PostgresDedicatedStrategy(admin_url),
            SecretBox(KeyRing.from_environment()),
            PasswordService(),
            modules=modules,
        )
    except VorpalError as exc:
        print(f"Refus : {exc.message}", file=sys.stderr)
        return 1
    finally:
        control.dispose()
    print("\n".join(report.lines()))
    if args.credentials_file is not None:
        args.credentials_file.write_text(json.dumps(report.credentials, indent=2, ensure_ascii=False), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
