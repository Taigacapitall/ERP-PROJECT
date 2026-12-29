#!/usr/bin/env python3
"""Active le module DGI (SIMULATEUR) pour une entreprise déjà provisionnée. Rejouable sans effet.

    python scripts/i4_activer_dgi.py <slug>      # puis redémarrer l'API
"""

from __future__ import annotations

import os
import sys

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from vorpal.plateforme.api.bootstrap import (
    CONTROL_URL_VARIABLE,
    normalize_database_url,
    require_setting,
)
from vorpal.plateforme.control.models import Entreprise


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(__doc__, file=sys.stderr)
        return 2
    engine = create_engine(normalize_database_url(require_setting(os.environ, CONTROL_URL_VARIABLE)))
    with Session(engine) as db:
        company = db.scalar(select(Entreprise).where(Entreprise.slug == argv[0]))
        if company is None:
            print(f"Entreprise introuvable : {argv[0]}", file=sys.stderr)
            return 1
        modules = list(company.modules_actifs or [])
        if "dgi" not in modules:
            company.modules_actifs = [*modules, "dgi"]
            db.commit()
        print(f"Modules de {company.slug} : {', '.join(company.modules_actifs)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
