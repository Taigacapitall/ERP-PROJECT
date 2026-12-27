#!/usr/bin/env python3
"""C6 : suspendre, réactiver, supprimer une entreprise.

  python scripts/c6_lifecycle.py suspend|cancel --entreprise SLUG --operateur NOM --motif TEXTE
  python scripts/c6_lifecycle.py reactivate ... [--echeance AAAA-MM-JJ]
  python scripts/c6_lifecycle.py request ... --confirmer SLUG [--delai 30]
  python scripts/c6_lifecycle.py execute --entreprise SLUG --operateur NOM --confirmer SLUG --export DOSSIER

L'export final est un ZIP NON CHIFFRÉ : le remettre au client puis l'effacer.
"""

from __future__ import annotations

import argparse
import os
import sys
from datetime import date
from pathlib import Path

from sqlalchemy import create_engine

from vorpal.core.errors import VorpalError
from vorpal.plateforme.api.bootstrap import (
    ADMIN_URL_VARIABLE,
    CONTROL_URL_VARIABLE,
    normalize_database_url,
    require_setting,
)
from vorpal.plateforme.backup.restore import RestoreService
from vorpal.plateforme.backup.service import BackupService
from vorpal.plateforme.backup.settings import BackupSettings
from vorpal.plateforme.security.secrets import KeyRing, SecretBox
from vorpal.plateforme.tenancy.changes_ops import scrub
from vorpal.plateforme.tenancy.lifecycle import LifecycleService
from vorpal.plateforme.tenancy.strategy import PostgresDedicatedStrategy
from vorpal.plateforme.tenancy.subscription_service import UNSET, SubscriptionService


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=("suspend", "reactivate", "request", "cancel", "execute"))
    parser.add_argument("--entreprise", required=True)
    parser.add_argument("--operateur", required=True)
    parser.add_argument("--motif", default="")
    parser.add_argument("--confirmer", default="")
    parser.add_argument("--delai", type=int, default=30)
    parser.add_argument("--echeance", type=date.fromisoformat)
    parser.add_argument("--export", type=Path)
    args = parser.parse_args()
    if args.command == "execute" and args.export is None:
        parser.error("--export est obligatoire")
    env = os.environ
    control = None
    try:
        control = create_engine(normalize_database_url(require_setting(env, CONTROL_URL_VARIABLE)))
        subs = SubscriptionService(control)
        extra = {}
        if args.command == "execute":
            admin = require_setting(env, ADMIN_URL_VARIABLE)
            box = SecretBox(KeyRing.from_environment(env))
            backups = BackupService(control, admin, box, BackupSettings.from_environ(env))
            restorer = RestoreService(
                control, admin, box, backups,
                pg_restore=env.get("VORPAL_PG_RESTORE", "").strip() or "pg_restore",
            )  # fmt: skip
            extra = {"backups": backups, "restorer": restorer,
                     "drop_database": PostgresDedicatedStrategy(admin).drop}  # fmt: skip
        service = LifecycleService(control, subs, **extra)
        company = subs.find_company_id(args.entreprise)
        who, why = args.operateur, args.motif
        if args.command == "suspend":
            service.suspend(company, operateur=who, motif=why)
        elif args.command == "reactivate":
            service.reactivate(company, operateur=who, motif=why, echeance=args.echeance or UNSET)
        elif args.command == "request":
            plan = service.request_deletion(
                company, operateur=who, motif=why, confirm=args.confirmer, delay_days=args.delai
            )
            print(f"Suppression possible à partir du {plan.due_at.isoformat()}.")
        elif args.command == "cancel":
            service.cancel_deletion(company, operateur=who, motif=why)
        else:
            service.execute_deletion(company, operateur=who, confirm=args.confirmer, export_dir=args.export)
        print("OK")
    except VorpalError as exc:
        print(f"REFUS : {scrub(exc.message)}", file=sys.stderr)
        return 1
    except Exception as exc:  # jamais de trace brute : elle pourrait contenir un secret
        print(f"ÉCHEC : {scrub(str(exc) or type(exc).__name__)}", file=sys.stderr)
        return 1
    else:
        return 0
    finally:
        if control is not None:
            control.dispose()


if __name__ == "__main__":
    sys.exit(main())
