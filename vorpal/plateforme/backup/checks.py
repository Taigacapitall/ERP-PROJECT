"""Contrôles bloquants d'une base restaurée (G4). Lecture seule."""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import psycopg
from sqlalchemy import create_engine
from sqlalchemy.engine import URL
from sqlalchemy.pool import NullPool

from vorpal.core.audit import AuditLog
from vorpal.core.config import AppConfig
from vorpal.core.context import AppContext
from vorpal.core.events import EventBus, InMemoryEventStore
from vorpal.core.security import AuthorizationService
from vorpal.core.services import ServiceRegistry
from vorpal.plateforme.audit.persistent_audit import PersistentAuditLog
from vorpal.plateforme.audit.schema import apply_schema
from vorpal.plateforme.backup import pg
from vorpal.plateforme.catalog import load_catalog, load_modules
from vorpal.plateforme.tenancy.migrator import read_versions
from vorpal.plateforme.tenancy.provisioner import default_module_factory

OK, NOT_APPLICABLE, FAILED = "ok", "sans objet", "échec"
AUDIT_TRIGGER = "plateforme_audit_ajout_seul"
_LINES = "compta_entry_lines"


@dataclass(frozen=True)
class Check:
    name: str
    status: str
    detail: str = ""


def known_versions() -> dict[str, int]:
    """Versions de schéma que CE code sait produire : modules installés sur une base SQLite vide.

    La Plateforme n'importe aucun module métier (R1) : on passe par le catalogue, comme le migrateur.
    Un module que la fabrique par défaut ne sait pas instancier reste inconnu (refus, jamais un oui).
    """
    log = logging.getLogger("vorpal.backup")
    engine = create_engine("sqlite://")
    try:
        apply_schema(engine)
        context = AppContext(
            event_bus=EventBus(store=InMemoryEventStore()),
            services=ServiceRegistry(),
            config=AppConfig(db_url="sqlite://"),
            db=engine,
            audit=AuditLog(),
            authz=AuthorizationService(),
            clock=lambda: datetime.now(UTC),
        )
        entries = load_catalog()
        loaded = load_modules(entries, log).loaded
        remaining = [e for e in entries if e.name in loaded and not e.is_archived]
        done: set[str] = set()
        while remaining:
            ready = [e for e in remaining if all(d in done for d in e.depends)]
            if not ready:
                break
            for entry in ready:
                remaining.remove(entry)
                try:
                    default_module_factory(entry, loaded[entry.name]).install(context)
                    done.add(entry.name)
                except Exception as exc:
                    log.debug("version inconnue pour %s (%s)", entry.name, type(exc).__name__)
        return read_versions(engine)
    finally:
        engine.dispose()


def _counts(expected: Mapping[str, int], actual: Mapping[str, int]) -> Check:
    wrong = sorted(k for k in {*expected, *actual} if expected.get(k) != actual.get(k))
    if wrong:
        detail = ", ".join(f"{k} : attendu {expected.get(k)}, trouvé {actual.get(k)}" for k in wrong[:5])
        return Check("comptages", FAILED, detail)
    return Check("comptages", OK, f"{len(actual)} tables")


def _versions(manifest: Mapping[str, int], actual: Mapping[str, int], known: Mapping[str, int]) -> Check:
    if not actual.get("plateforme"):
        return Check("versions de schéma", FAILED, "schéma Plateforme absent")
    if dict(manifest) != dict(actual):
        return Check("versions de schéma", FAILED, "différentes de celles relevées à la sauvegarde")
    bad = sorted(m for m, v in actual.items() if m not in known or v > known[m])
    if bad:
        return Check("versions de schéma", FAILED, f"inconnues de ce code ou plus récentes : {', '.join(bad)}")
    return Check("versions de schéma", OK, ", ".join(f"{m}=v{v}" for m, v in sorted(actual.items())))


def _audit(url: URL, database: str, conn: psycopg.Connection[Any]) -> list[Check]:
    engine = create_engine(url.set(drivername="postgresql+psycopg", database=database), poolclass=NullPool)
    try:
        intact = PersistentAuditLog(engine).verify_chain()
    finally:
        engine.dispose()
    trigger = conn.execute(
        "SELECT 1 FROM pg_trigger WHERE tgname = %s AND tgenabled <> 'D' "
        "AND tgrelid = to_regclass('public.plateforme_audit')",
        (AUDIT_TRIGGER,),
    ).fetchone()
    return [
        Check("chaîne d'audit", OK if intact else FAILED, "" if intact else "rompue, modifiée ou tronquée"),
        Check("audit en ajout seul", OK if trigger else FAILED, "" if trigger else "trigger absent ou désactivé"),
    ]


def _balance(conn: psycopg.Connection[Any], versions: Mapping[str, int]) -> Check:
    name = "équilibre débit-crédit"
    present = conn.execute("SELECT to_regclass(%s)", (f"public.{_LINES}",)).fetchone()
    if present is None or present[0] is None:
        if "comptabilite" in versions:
            return Check(name, FAILED, f"table {_LINES} absente alors que la comptabilité est installée")
        return Check(name, NOT_APPLICABLE, "pas de comptabilité dans cette entreprise")
    rows = conn.execute(
        "SELECT entry_id FROM public.compta_entry_lines GROUP BY entry_id "
        "HAVING sum(debit_minor) <> sum(credit_minor) ORDER BY entry_id LIMIT 5"
    ).fetchall()
    if rows:
        return Check(name, FAILED, "écritures déséquilibrées : " + ", ".join(str(r[0]) for r in rows))
    return Check(name, OK)


def _ownership(conn: psycopg.Connection[Any], role: str) -> Check:
    rows = conn.execute(
        "SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
        "WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p', 'S', 'v', 'm') "
        "AND pg_get_userbyid(c.relowner) <> %s "
        "UNION ALL SELECT p.proname FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace "
        "WHERE n.nspname = 'public' AND pg_get_userbyid(p.proowner) <> %s LIMIT 5",
        (role, role),
    ).fetchall()
    if rows:
        return Check("propriété des objets", FAILED, "mauvais propriétaire : " + ", ".join(str(r[0]) for r in rows))
    return Check("propriété des objets", OK)


def run_checks(
    url: URL, database: str, role: str, manifest: Mapping[str, Any],
    *, known: Callable[[], dict[str, int]] = known_versions,
) -> list[Check]:  # fmt: skip
    """Tous les contrôles sur ``database``. Un contrôle qui plante est un échec, jamais un succès."""
    results: list[Check] = []
    with pg.connect(url, database) as conn:
        facts = pg.describe(conn)
        versions: dict[str, int] = facts["versions_schema"]
        steps: tuple[tuple[str, Callable[[], list[Check]]], ...] = (
            ("comptages", lambda: [_counts(manifest["comptages"], facts["comptages"])]),
            ("versions de schéma", lambda: [_versions(manifest["versions_schema"], versions, known())]),
            ("chaîne d'audit", lambda: _audit(url, database, conn)),
            ("équilibre débit-crédit", lambda: [_balance(conn, versions)]),
            ("propriété des objets", lambda: [_ownership(conn, role)]),
        )
        for name, step in steps:
            try:
                results.extend(step())
            except Exception as exc:
                results.append(Check(name, FAILED, f"contrôle impossible ({type(exc).__name__})"))
    return results
