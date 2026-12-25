"""Restauration vérifiée (G4).

    python scripts/g4_restore.py verifier ID | --entreprise SLUG | --toutes
    python scripts/g4_restore.py restaurer ID --dry-run
    python scripts/g4_restore.py restaurer ID --confirmer SLUG
    python scripts/g4_restore.py revenir SLUG --confirmer SLUG
    python scripts/g4_restore.py bases SLUG          # anciennes bases conservées
    python scripts/g4_restore.py reprendre SLUG      # après une commande tuée en pleine bascule

Les identifiants de sauvegarde viennent de ``scripts/g3_backup.py lister SLUG``.
Configuration : celle de G3, plus VORPAL_PG_RESTORE (facultatif).
Code de sortie : 0 succès, 1 échec, 2 configuration.
"""

from __future__ import annotations

import argparse
import logging
import os
import signal
import sys
from collections.abc import Mapping, Sequence

from sqlalchemy import create_engine

from vorpal.core.errors import VorpalError
from vorpal.plateforme.api.bootstrap import (
    ADMIN_URL_VARIABLE,
    CONTROL_URL_VARIABLE,
    normalize_database_url,
    require_setting,
)
from vorpal.plateforme.backup.pg import PgToolError
from vorpal.plateforme.backup.restore import (
    DEFAULT_DRAIN_SECONDS,
    Outcome,
    Report,
    RestoreService,
)
from vorpal.plateforme.backup.service import BackupError, BackupService
from vorpal.plateforme.backup.settings import BackupSettings
from vorpal.plateforme.security.secrets import KeyRing, SecretBox
from vorpal.plateforme.tenancy.changes_ops import scrub


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Restauration vérifiée Vorpal (G4).")
    sub = parser.add_subparsers(dest="command", required=True)
    verify = sub.add_parser("verifier").add_mutually_exclusive_group(required=True)
    verify.add_argument("id", nargs="?")
    verify.add_argument("--entreprise", metavar="SLUG")
    verify.add_argument("--toutes", action="store_true")
    restore = sub.add_parser("restaurer")
    restore.add_argument("id")
    mode = restore.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--confirmer", metavar="SLUG")
    restore.add_argument("--delai", type=float, default=DEFAULT_DRAIN_SECONDS)
    revert = sub.add_parser("revenir")
    revert.add_argument("slug")
    revert.add_argument("--confirmer", metavar="SLUG", required=True)
    revert.add_argument("--delai", type=float, default=DEFAULT_DRAIN_SECONDS)
    sub.add_parser("bases").add_argument("slug")
    sub.add_parser("reprendre").add_argument("slug")
    return parser


def _print_report(report: Report) -> int:
    print(f"{report.slug} : sauvegarde {report.backup_id} : {'CONFORME' if report.ok else 'REFUSÉE'}")
    print("\n".join(report.lines()))
    return 0 if report.ok else 1


def _print_outcome(outcome: Outcome) -> int:
    print(f"{outcome.slug} : base {outcome.database} en service.")
    if outcome.kept:
        print(f"Ancienne base conservée : {outcome.kept}")
    if outcome.maintenance:
        print(
            "MAINTENANCE CONSERVÉE : schéma en retard. Lancez « python -m "
            f"vorpal.plateforme.tenancy.migrator migrate-tenants --sauvegarde-confirmee --tenant {outcome.slug} »."
        )
    return 0


def _run(service: RestoreService, args: argparse.Namespace) -> int:
    if args.command == "verifier":
        if args.id:
            return _print_report(service.verify(args.id))
        code = 0
        for slug in service.backups.provisioned() if args.toutes else [args.entreprise]:
            try:
                code |= _print_report(service.verify(service.latest(slug)))
            except (BackupError, VorpalError, PgToolError) as exc:
                code = 1
                print(f"{slug} : ÉCHEC : {scrub(str(exc))}", file=sys.stderr)
        return code
    if args.command == "restaurer":
        if args.dry_run:
            code = _print_report(service.dry_run(args.id))
            print("Simulation : rien n'a été basculé.")
            return code
        return _print_outcome(service.restore(args.id, args.confirmer))
    if args.command == "revenir":
        return _print_outcome(service.revert(args.slug, args.confirmer))
    if args.command == "bases":
        print("\n".join(service.kept_databases(args.slug)) or "Aucune base conservée.")
        return 0
    late = service.resume(args.slug)
    print("Maintenance conservée : schéma en retard (voir migrate-tenants)." if late else "Entreprise remise en service.")
    return 0


def _stop(signum: int, _frame: object) -> None:
    raise SystemExit(128 + signum)  # les blocs « finally » effacent le clair et les bases temporaires


def main(argv: Sequence[str] | None = None, env: Mapping[str, str] | None = None) -> int:
    args = _parser().parse_args(argv)
    source = os.environ if env is None else env
    try:
        control = create_engine(normalize_database_url(require_setting(source, CONTROL_URL_VARIABLE)))
        admin_url = require_setting(source, ADMIN_URL_VARIABLE)
        box = SecretBox(KeyRing.from_environment(source))
        backups = BackupService(control, admin_url, box, BackupSettings.from_environ(source))
        service = RestoreService(
            control, admin_url, box, backups,
            pg_restore=source.get("VORPAL_PG_RESTORE", "").strip() or "pg_restore",
            drain_seconds=max(0.0, getattr(args, "delai", DEFAULT_DRAIN_SECONDS)),
        )  # fmt: skip
    except VorpalError as exc:
        print(f"Configuration invalide : {scrub(exc.message)}", file=sys.stderr)
        return 2
    try:
        return _run(service, args)
    except Exception as exc:  # jamais de trace brute : elle pourrait contenir une URL avec mot de passe
        print(f"ÉCHEC : {scrub(str(exc) or type(exc).__name__)}", file=sys.stderr)
        return 1
    finally:
        control.dispose()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGHUP, _stop)
    sys.exit(main())
