#!/usr/bin/env python3
"""Exploitation de l'accès de support (brique C5). SEUL endroit qui crée un opérateur Vorpal.

Environnement : ``VORPAL_CONTROL_DATABASE_URL`` ; pour ``ajouter``, la clé maître (``VORPAL_MASTER_KEY``
ou ``VORPAL_MASTER_KEY_FILE``), qui chiffre le second facteur.

    python scripts/c5_support.py ajouter support@vorpal.cd --nom "Support Vorpal"
    python scripts/c5_support.py lister
    python scripts/c5_support.py retirer support@vorpal.cd
    python scripts/c5_support.py revoquer <slug-entreprise>

``ajouter`` affiche UNE fois le mot de passe temporaire (compte neuf), le secret TOTP et les codes de
secours. Rien n'est enregistré tant que le code TOTP n'est pas confirmé.
"""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Callable, Mapping
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import create_engine, select, update
from sqlalchemy.orm import Session

from vorpal.core.errors import VorpalError
from vorpal.plateforme.control.models import Appartenance, Entreprise, Utilisateur
from vorpal.plateforme.control.models import Session as SessionModel
from vorpal.plateforme.control.users import create_user_with_temporary_password, normalize_email
from vorpal.plateforme.security import support
from vorpal.plateforme.security.clock import Clock, utc_now
from vorpal.plateforme.security.passwords import PasswordService
from vorpal.plateforme.security.secrets import KeyRing, SecretBox
from vorpal.plateforme.security.totp import TotpService, has_active_factor

CONTROL_URL_VARIABLE = "VORPAL_CONTROL_DATABASE_URL"
Ask = Callable[[str], str]
Out = Callable[[str], None]


class CliError(Exception):
    pass


def _revoke_sessions(db: Session, user_id: str, clock: Clock) -> None:
    db.execute(
        update(SessionModel)
        .where(SessionModel.utilisateur_id == user_id, SessionModel.revoque_le.is_(None))
        .values(revoque_le=clock())
    )


def _user(db: Session, email: str) -> Utilisateur | None:
    return db.scalar(select(Utilisateur).where(Utilisateur.email == normalize_email(email)))


def add_operator(
    db: Session, email: str, nom: str, totp: TotpService, ask: Ask, out: Out, clock: Clock
) -> None:
    user = _user(db, email)
    if user is None:
        user, temporary = create_user_with_temporary_password(
            db, email=email, nom=nom, hasher=PasswordService()
        )
        out(f"Mot de passe temporaire (affiché une seule fois) : {temporary}")
    elif db.scalar(select(Appartenance.id).where(Appartenance.utilisateur_id == user.id).limit(1)):
        raise CliError("Ce compte est membre d'une entreprise : il ne peut pas devenir opérateur.")
    elif not user.actif:
        raise CliError("Ce compte est désactivé.")
    if not has_active_factor(db, user.id):
        enrollment = totp.begin_enrollment(db, user)
        out(f"Secret TOTP : {enrollment.secret}")
        out(f"URI à enregistrer dans l'application d'authentification : {enrollment.uri}")
        codes = totp.confirm_enrollment(db, user.id, ask("Code à 6 chiffres affiché : ").strip())
        out("Codes de secours (affichés une seule fois) : " + " ".join(codes))
    user.operateur_vorpal = True
    _revoke_sessions(db, user.id, clock)  # aucune session antérieure au second facteur ne survit
    out(f"Opérateur enregistré : {user.email}")


def remove_operator(db: Session, email: str, out: Out, clock: Clock) -> None:
    user = _user(db, email)
    if user is None or not user.operateur_vorpal:
        raise CliError("Aucun opérateur avec ce courriel.")
    count = support.revoke_grants(db, operator_id=user.id, now=clock())
    user.operateur_vorpal = False
    _revoke_sessions(db, user.id, clock)
    out(f"Opérateur retiré : {user.email} ({count} octroi(s) révoqué(s)).")


def revoke_company(db: Session, slug: str, out: Out, clock: Clock) -> None:
    company_id = db.scalar(select(Entreprise.id).where(Entreprise.slug == slug))
    if company_id is None:
        raise CliError("Entreprise introuvable.")
    count = support.revoke_grants(db, entreprise_id=company_id, now=clock())
    support.journal(db, None, company_id, "support.revoke.exploitation", {"octrois_revoques": count})
    out(f"{count} octroi(s) révoqué(s) pour {slug}.")


def main(
    argv: list[str] | None = None,
    *,
    env: Mapping[str, str] | None = None,
    ask: Ask = input,
    out: Out = print,
    clock: Clock = utc_now,
) -> int:
    parser = argparse.ArgumentParser(description="Opérateurs et octrois de support Vorpal.")
    commands = parser.add_subparsers(dest="command", required=True)
    add = commands.add_parser("ajouter", help="créer ou promouvoir un opérateur (TOTP exigé)")
    add.add_argument("email")
    add.add_argument("--nom", default="Support Vorpal")
    commands.add_parser("lister", help="lister les opérateurs")
    commands.add_parser("retirer", help="retirer un opérateur").add_argument("email")
    commands.add_parser("revoquer", help="révoquer les octrois d'une entreprise").add_argument("slug")
    args = parser.parse_args(argv)
    source = os.environ if env is None else env
    url = source.get(CONTROL_URL_VARIABLE, "").strip()
    if not url:
        out(f"ERREUR : {CONTROL_URL_VARIABLE} est absente.")
        return 2
    engine = create_engine(url.replace("postgresql://", "postgresql+psycopg://", 1))
    try:
        with Session(engine) as db:
            if args.command == "ajouter":
                box = SecretBox(KeyRing.from_environment(source))
                totp = TotpService(box, clock=clock)
                add_operator(db, args.email, args.nom, totp, ask, out, clock)
            elif args.command == "retirer":
                remove_operator(db, args.email, out, clock)
            elif args.command == "revoquer":
                revoke_company(db, args.slug, out, clock)
            else:
                for user in support.list_operators(db):
                    factor = "TOTP actif" if has_active_factor(db, user.id) else "SANS TOTP"
                    out(f"{user.email}  ({factor})")
            db.commit()
    except (CliError, VorpalError) as exc:
        out(f"ERREUR : {exc}")
        return 1
    finally:
        engine.dispose()
    return 0


if __name__ == "__main__":
    sys.exit(main())
