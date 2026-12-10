#!/usr/bin/env python3
"""Met les bases d'entreprise déjà provisionnées au schéma D7 (journal des changements).

Pour chaque entreprise : migration Plateforme v2 (idempotente), pose des triggers sur les tables
métier présentes et amorçage des lignes antérieures, dans une transaction par entité (aucune fenêtre
de perte). Relançable à volonté : reprend sur les entreprises restantes. Code de sortie 1 si au moins
une entreprise a échoué.

  python scripts/d7_migrate_tenants.py --dry-run
  python scripts/d7_migrate_tenants.py [--tenant SLUG ...]
"""

from __future__ import annotations

import argparse
import json
import sys

from _d7_compose import compose

from vorpal.plateforme.tenancy.changes_ops import exit_code, migrate_tenants


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--control-url")
    parser.add_argument("--admin-url")
    parser.add_argument("--tenant", action="append", default=[], help="slug à traiter (répétable)")
    parser.add_argument("--dry-run", action="store_true", help="ne rien modifier, dire ce qui serait fait")
    parser.add_argument("--json", action="store_true", help="rapport au format JSON")
    args = parser.parse_args(argv)
    control, open_engine = compose(args.control_url, args.admin_url)
    reports = migrate_tenants(control, open_engine, only=args.tenant or None, dry_run=args.dry_run)
    if args.json:
        print(json.dumps([r.__dict__ for r in reports], ensure_ascii=False, indent=2))
    else:
        for report in reports:
            print(report.line())
    return exit_code(reports)


if __name__ == "__main__":
    sys.exit(main())
