#!/usr/bin/env python3
"""Ouvre des entreprises et garde leurs contextes, le temps d'une mesure mémoire (G6, lecture seule).

    python scripts/g6_mesure.py [--entreprises 5] [--secondes 20]
Affiche « OUVERTES n MO x » : mémoire Python prise par les n contextes ouverts.
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session

from vorpal.plateforme.api.bootstrap import (
    ADMIN_URL_VARIABLE,
    CONTROL_URL_VARIABLE,
    normalize_database_url,
    require_setting,
)
from vorpal.plateforme.catalog import load_catalog
from vorpal.plateforme.control.models import Entreprise
from vorpal.plateforme.security.secrets import KeyRing, SecretBox
from vorpal.plateforme.tenancy.runtime import RuntimeSettings, TenantRuntime
from vorpal.plateforme.tenancy.strategy import PostgresDedicatedStrategy


def rss_mb() -> float:
    for line in Path("/proc/self/status").read_text().splitlines():
        if line.startswith("VmRSS:"):
            return int(line.split()[1]) / 1024
    return 0.0


def main() -> int:
    parser = argparse.ArgumentParser(description="Mesure mémoire par entreprise (G6).")
    parser.add_argument("--entreprises", type=int, default=5)
    parser.add_argument("--secondes", type=int, default=20)
    args = parser.parse_args()
    env = os.environ
    control = create_engine(normalize_database_url(require_setting(env, CONTROL_URL_VARIABLE)))
    settings = RuntimeSettings.from_environ(env)
    with Session(control) as db:
        query = select(Entreprise.id).where(Entreprise.statut == "active")
        ids = list(db.scalars(query.limit(min(args.entreprises, settings.max_contexts))))
    runtime = TenantRuntime(
        control,
        PostgresDedicatedStrategy(require_setting(env, ADMIN_URL_VARIABLE)),
        SecretBox(KeyRing.from_environment(env)),
        load_catalog(),
        settings=settings,
    )
    leases = []
    before = rss_mb()
    try:
        for entreprise_id in ids:
            lease = runtime.acquire(entreprise_id)
            leases.append(lease)
            with lease.value.engine.connect() as conn:
                conn.execute(text("SELECT 1"))
        print(f"OUVERTES {len(leases)} MO {rss_mb() - before:.1f}", flush=True)
        time.sleep(args.secondes)
    finally:
        for lease in leases:
            lease.release()
        runtime.close()
        control.dispose()
    return 0


if __name__ == "__main__":
    sys.exit(main())
