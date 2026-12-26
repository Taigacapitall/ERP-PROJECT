#!/usr/bin/env python3
"""Entreprises et comptes sur le serveur (brique G6). Aucune route, aucune règle métier.

    python scripts/g6_entreprise.py creer SLUG "Nom" --courriel a@b.cd --admin "Prénom Nom"
    python scripts/g6_entreprise.py 2fa a@b.cd [--remplacer]
    python scripts/g6_entreprise.py motdepasse a@b.cd
    python scripts/g6_entreprise.py lister

``2fa`` existe parce que le rôle propriétaire exige la double authentification et qu'aucun écran ne
permet encore de l'activer (P4) : sans cette commande, personne ne peut travailler après l'installation.
Les secrets sont affichés UNE fois. Code de sortie : 0 succès, 1 refus, 2 configuration.
"""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Callable, Mapping, Sequence

from sqlalchemy import create_engine, delete, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from vorpal.core.errors import VorpalError
from vorpal.plateforme.api.bootstrap import (
    ADMIN_URL_VARIABLE,
    CONTROL_URL_VARIABLE,
    normalize_database_url,
    require_setting,
)
from vorpal.plateforme.catalog import load_catalog
from vorpal.plateforme.control.models import CodeSecours, Entreprise, FacteurTotp, Utilisateur
from vorpal.plateforme.control.users import normalize_email, reset_password
from vorpal.plateforme.security.passwords import PasswordService
from vorpal.plateforme.security.secrets import KeyRing, SecretBox
from vorpal.plateforme.security.totp import TotpService, has_active_factor
from vorpal.plateforme.tenancy.changes_ops import scrub
from vorpal.plateforme.tenancy.provisioner import TenantProvisioner
from vorpal.plateforme.tenancy.strategy import PostgresDedicatedStrategy

Ask = Callable[[str], str]
Out = Callable[[str], None]
_ATTEMPTS = 3


class CliError(Exception):
    pass


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Entreprises et comptes (G6).")
    sub = parser.add_subparsers(dest="command", required=True)
    create = sub.add_parser("creer")
    create.add_argument("slug")
    create.add_argument("nom")
    create.add_argument("--courriel", required=True)
    create.add_argument("--admin", required=True, help="nom de la personne qui administre")
    second = sub.add_parser("2fa")
    second.add_argument("courriel")
    second.add_argument("--remplacer", action="store_true", help="téléphone perdu : nouveau secret")
    sub.add_parser("motdepasse").add_argument("courriel")
    sub.add_parser("lister")
    return parser


def _user(db: Session, email: str) -> Utilisateur:
    user = db.scalar(select(Utilisateur).where(Utilisateur.email == normalize_email(email)))
    if user is None:
        raise CliError("Aucun compte avec ce courriel.")
    return user


def _second_factor(
    control: Engine, box: SecretBox, args: argparse.Namespace, ask: Ask, out: Out
) -> None:
    totp = TotpService(box)
    with Session(control) as db:
        user = _user(db, args.courriel)
        if has_active_factor(db, user.id):
            if not args.remplacer:
                raise CliError("La double authentification est déjà active (--remplacer).")
            db.execute(delete(CodeSecours).where(CodeSecours.utilisateur_id == user.id))
            db.execute(delete(FacteurTotp).where(FacteurTotp.utilisateur_id == user.id))
            db.flush()
        enrollment = totp.begin_enrollment(db, user)
        out(f"Clé à saisir dans l'application d'authentification : {enrollment.secret}")
        out(f"(ou URI : {enrollment.uri})")
        for attempt in range(_ATTEMPTS):
            try:
                codes = totp.confirm_enrollment(
                    db, user.id, ask("Code à 6 chiffres affiché : ").strip()
                )
                break
            except VorpalError as exc:
                if attempt == _ATTEMPTS - 1:
                    raise  # rien n'est validé : l'ancien facteur reste
                out(f"{exc.message} Réessayez avec le code suivant.")
        db.commit()
    out("Codes de secours (affichés une seule fois, à garder sur papier) : " + " ".join(codes))


def main(
    argv: Sequence[str] | None = None,
    *,
    env: Mapping[str, str] | None = None,
    ask: Ask = input,
    out: Out = print,
) -> int:
    args = _parser().parse_args(argv)
    source = os.environ if env is None else env
    try:
        control = create_engine(
            normalize_database_url(require_setting(source, CONTROL_URL_VARIABLE))
        )
        box = SecretBox(KeyRing.from_environment(source))
        admin_url = require_setting(source, ADMIN_URL_VARIABLE)
    except VorpalError as exc:
        print(f"Configuration invalide : {scrub(exc.message)}", file=sys.stderr)
        return 2
    try:
        if args.command == "creer":
            provisioner = TenantProvisioner(
                control,
                PostgresDedicatedStrategy(admin_url),
                box,
                PasswordService(),
                load_catalog(),
            )
            result = provisioner.provision_new(
                args.slug, args.nom, admin_email=args.courriel, admin_nom=args.admin
            )
            out(f"Entreprise prête : {args.slug} (modules : {', '.join(result.modules)})")
            if result.admin_temporary_password:
                out(f"Mot de passe temporaire (une seule fois) : {result.admin_temporary_password}")
            else:
                out("Compte déjà existant : mot de passe inchangé.")
            out(f"À faire ensuite : activer la double authentification (2fa {args.courriel}).")
        elif args.command == "2fa":
            _second_factor(control, box, args, ask, out)
        elif args.command == "motdepasse":
            with Session(control) as db:
                temporary = reset_password(
                    db, _user(db, args.courriel).id, hasher=PasswordService()
                )
                db.commit()
            out(f"Mot de passe temporaire (une seule fois) : {temporary}")
        else:
            with Session(control) as db:
                for row in db.scalars(select(Entreprise).order_by(Entreprise.slug)):
                    out(f"{row.slug:24} {row.statut:12} {row.nom}")
    except (CliError, VorpalError) as exc:
        print(f"Refus : {scrub(str(exc))}", file=sys.stderr)
        return 1
    finally:
        control.dispose()
    return 0


if __name__ == "__main__":
    sys.exit(main())
