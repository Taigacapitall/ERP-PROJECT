"""Sauvegardes (G3).

    python scripts/g3_backup.py sauvegarder SLUG | --toutes
    python scripts/g3_backup.py lister SLUG
    python scripts/g3_backup.py controler ID            # empreinte et déchiffrement ; ne « vérifie » pas (G4)
    python scripts/g3_backup.py politique SLUG [--quotidiennes N] [--hebdomadaires N] [--mensuelles N]
                                [--automatique oui|non] [--confirmer SLUG]
    python scripts/g3_backup.py exporter SLUG --sortie export.zip     # NON CHIFFRÉ
    python scripts/g3_backup.py capacite

Configuration : VORPAL_CONTROL_DATABASE_URL, VORPAL_ADMIN_DATABASE_URL, VORPAL_MASTER_KEY(_FILE),
VORPAL_BACKUP_DIR, VORPAL_BACKUP_OFFSITE_DIR. Code de sortie : 0 succès, 1 échec, 2 configuration.
"""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Mapping, Sequence
from dataclasses import replace
from pathlib import Path

from sqlalchemy import create_engine

from vorpal.core.errors import VorpalError
from vorpal.plateforme.api.bootstrap import (
    ADMIN_URL_VARIABLE,
    CONTROL_URL_VARIABLE,
    normalize_database_url,
    require_setting,
)
from vorpal.plateforme.backup.service import BackupError, BackupService
from vorpal.plateforme.backup.settings import BackupSettings
from vorpal.plateforme.security.secrets import KeyRing, SecretBox
from vorpal.plateforme.tenancy.changes_ops import scrub


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Sauvegardes Vorpal (G3).")
    sub = parser.add_subparsers(dest="command", required=True)
    save = sub.add_parser("sauvegarder")
    target = save.add_mutually_exclusive_group(required=True)
    target.add_argument("slug", nargs="?")
    target.add_argument("--toutes", action="store_true")
    sub.add_parser("lister").add_argument("slug")
    sub.add_parser("controler").add_argument("id")
    policy = sub.add_parser("politique")
    policy.add_argument("slug")
    policy.add_argument("--quotidiennes", type=int)
    policy.add_argument("--hebdomadaires", type=int)
    policy.add_argument("--mensuelles", type=int)
    policy.add_argument("--automatique", choices=("oui", "non"))
    policy.add_argument("--confirmer", metavar="SLUG")
    export = sub.add_parser("exporter")
    export.add_argument("slug")
    export.add_argument("--sortie", required=True, type=Path)
    sub.add_parser("capacite")
    return parser


def _policy(service: BackupService, args: argparse.Namespace) -> int:
    company = service.company(args.slug)
    current = service.policy(company.id)
    changes = {
        name: value
        for name, value in (
            ("daily", args.quotidiennes), ("weekly", args.hebdomadaires), ("monthly", args.mensuelles),
            ("auto", None if args.automatique is None else args.automatique == "oui"),
        )
        if value is not None
    }
    if changes:
        wanted = replace(current, **changes)
        reduced = (
            wanted.daily < current.daily or wanted.weekly < current.weekly
            or wanted.monthly < current.monthly or (current.auto and not wanted.auto)
        )  # fmt: skip
        if reduced and args.confirmer != company.slug:
            print(f"Réduction de la protection : ajoutez --confirmer {company.slug}", file=sys.stderr)
            return 1
        service.set_policy(company.id, wanted)
        current = wanted
    print(
        f"{company.slug} : {current.daily} quotidiennes, {current.weekly} hebdomadaires, "
        f"{current.monthly} mensuelles, automatique {'oui' if current.auto else 'non (sécurité hebdomadaire)'}"
    )
    return 0


def _run(service: BackupService, args: argparse.Namespace) -> int:
    if args.command == "sauvegarder":
        failed = 0
        for slug in service.provisioned() if args.toutes else [args.slug]:
            try:
                info = service.backup(service.company(slug))
                print(f"{slug} : sauvegarde {info.id} ({info.size} octets), NON VÉRIFIÉE (voir G4)")
            except (BackupError, VorpalError) as exc:
                failed += 1
                print(f"{slug} : ÉCHEC : {scrub(str(exc))}", file=sys.stderr)
        return 1 if failed else 0
    if args.command == "lister":
        for row in service.history(service.company(args.slug).id):
            print(f"{row.id}  {row.cree_le:%Y-%m-%d %H:%M}  {row.statut:9}  {row.taille_octets or '-'}")
        return 0
    if args.command == "controler":
        with service.open_backup(args.id) as (manifest, dump):
            print(f"lisible : {manifest['slug']}, {len(manifest['comptages'])} tables, {dump.stat().st_size} octets")
        return 0
    if args.command == "politique":
        return _policy(service, args)
    if args.command == "exporter":
        count = service.export(service.company(args.slug), args.sortie)
        print(f"{count} tables exportées dans {args.sortie}. Fichier NON CHIFFRÉ : protégez-le.")
        return 0
    sizes = service.capacity()
    print(f"prévu à conservation pleine : {sizes['prevus']} octets ; libre : {sizes['libres']} octets")
    return 0 if sizes["libres"] > sizes["prevus"] else 1


def main(argv: Sequence[str] | None = None, env: Mapping[str, str] | None = None) -> int:
    args = _parser().parse_args(argv)
    source = os.environ if env is None else env
    try:
        control = create_engine(normalize_database_url(require_setting(source, CONTROL_URL_VARIABLE)))
        service = BackupService(
            control, require_setting(source, ADMIN_URL_VARIABLE),
            SecretBox(KeyRing.from_environment(source)), BackupSettings.from_environ(source),
        )  # fmt: skip
    except VorpalError as exc:
        print(f"Configuration invalide : {scrub(exc.message)}", file=sys.stderr)
        return 2
    try:
        return _run(service, args)
    except (BackupError, VorpalError, OSError) as exc:
        print(f"ÉCHEC : {scrub(str(exc))}", file=sys.stderr)
        return 1
    finally:
        control.dispose()


if __name__ == "__main__":
    sys.exit(main())
