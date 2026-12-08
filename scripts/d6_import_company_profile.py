#!/usr/bin/env python3
"""Reprise d'un ancien profil JSON dans la base de contrôle (brique D6). IDEMPOTENT.

Usage : python scripts/d6_import_company_profile.py --database-url URL --slug acme --file profil.json
        [--overwrite] [--dry-run]

Ne remplit que les champs VIDES (``--overwrite`` remplace aussi les champs renseignés). Relancer la
commande ne change rien. Clés reconnues : nom|name, nif|NIF|tax_id, rccm|RCCM, adresse|address ; les
autres clés sont listées comme ignorées. Le format réel de l'ancien JSON n'a pas été fourni :
vérifier d'abord avec ``--dry-run``. Seuls les noms de champs sont affichés, jamais les valeurs.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from vorpal.core.errors import VorpalError
from vorpal.plateforme.control import team


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database-url", required=True)
    parser.add_argument("--slug", required=True)
    parser.add_argument("--file", required=True, type=Path)
    parser.add_argument("--overwrite", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    data = json.loads(args.file.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        print("Le JSON doit être un objet.", file=sys.stderr)
        return 2
    engine = create_engine(args.database_url)
    try:
        with Session(engine) as db:
            result, ignored = team.import_company_profile(
                db, slug=args.slug, data=data, now=datetime.now(UTC), overwrite=args.overwrite
            )
            changed = sorted(k for k in result.after if result.after[k] != result.before[k])
            if args.dry_run:
                db.rollback()
            else:
                db.commit()
    except VorpalError as exc:
        print(f"Refus ({exc.code}) : {exc.message}", file=sys.stderr)
        return 1
    finally:
        engine.dispose()
    mode = "SIMULATION" if args.dry_run else "ÉCRIT"
    print(f"{mode} : champs modifiés = {changed or 'aucun'} ; clés ignorées = {ignored or 'aucune'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
