#!/usr/bin/env python3
"""Active la Trésorerie pour une entreprise déjà provisionnée. Rejouable sans effet.

    python scripts/t1_activer_tresorerie.py <slug>      # puis redémarrer l'API

Ajoute le module et, aux rôles standard de l'entreprise, les seuls droits ``tresorerie.*`` :
les autres droits des rôles ne sont pas touchés.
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
from vorpal.plateforme.catalog import load_catalog
from vorpal.plateforme.control.models import Entreprise, Role
from vorpal.plateforme.security.rbac import known_permissions, load_default_roles


def activate(db: Session, slug: str) -> bool:
    company = db.scalar(select(Entreprise).where(Entreprise.slug == slug))
    if company is None:
        return False
    modules = list(company.modules_actifs or [])
    if "tresorerie" not in modules:
        company.modules_actifs = [*modules, "tresorerie"]
    defaults = {role.code: role.permissions for role in load_default_roles(known_permissions(load_catalog()))}
    for role in db.scalars(select(Role).where(Role.entreprise_id == company.id)):
        added = {p for p in defaults.get(role.code, ()) if p.startswith("tresorerie.")}
        role.permissions = sorted(set(role.permissions) | added)
    db.commit()
    return True


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(__doc__, file=sys.stderr)
        return 2
    engine = create_engine(normalize_database_url(require_setting(os.environ, CONTROL_URL_VARIABLE)))
    with Session(engine) as db:
        if not activate(db, argv[0]):
            print(f"Entreprise introuvable : {argv[0]}", file=sys.stderr)
            return 1
    print(f"Trésorerie activée pour {argv[0]}. Redémarrez l'API.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
