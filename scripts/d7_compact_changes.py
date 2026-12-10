#!/usr/bin/env python3
"""Compacte le journal des changements de chaque entreprise (D7).

La rétention des marqueurs de suppression vient de la configuration Plateforme
(``VORPAL_CHANGES_TOMBSTONE_DAYS``, 90 jours par défaut ; ``--days`` la remplace pour cette exécution).
"""

from __future__ import annotations

import argparse
import sys
from datetime import timedelta

from _d7_compose import compose

from vorpal.plateforme.settings import ChangesSettings
from vorpal.plateforme.tenancy.changes_ops import compact_tenants, exit_code


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--control-url")
    parser.add_argument("--admin-url")
    parser.add_argument("--tenant", action="append", default=[])
    parser.add_argument("--days", type=int, help="remplace la rétention configurée")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    settings = ChangesSettings.from_environ()
    days = args.days if args.days is not None else settings.tombstone_retention_days
    control, open_engine = compose(args.control_url, args.admin_url)
    reports = compact_tenants(
        control, open_engine, retention=timedelta(days=days), only=args.tenant or None, dry_run=args.dry_run
    )
    for report in reports:
        print(report.line())
    return exit_code(reports)


if __name__ == "__main__":
    sys.exit(main())
