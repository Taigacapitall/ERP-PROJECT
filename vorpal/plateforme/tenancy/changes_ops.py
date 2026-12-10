"""Opérations d'exploitation du flux de changements (D7) sur l'ensemble des entreprises.

Utilisé par ``scripts/d7_migrate_tenants.py`` (migration des bases déjà provisionnées) et
``scripts/d7_compact_changes.py`` (compactage). Aucune migration implicite : ``TenantRuntime`` refuse
une base en retard (``tenant_schema_outdated``) et c'est cette exploitation, lancée à la main, qui la
met à niveau.

Propriétés :
- **idempotent** : relancer ne change rien sur une base à jour ;
- **reprise** : chaque entreprise est traitée seule ; un échec est rapporté et les autres continuent,
  relancer reprend sur les seules entreprises restantes ;
- **concurrence** : sérialisée par la base elle-même (verrou consultatif PostgreSQL, ``BEGIN IMMEDIATE``
  SQLite, voir ``audit.changes``) : deux exécutions simultanées donnent le même résultat final ;
- **rapport précis** par entreprise ; les messages d'erreur sont épurés (jamais de mot de passe).
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from vorpal.core.db import SchemaMigrationManager
from vorpal.plateforme.audit.changes import (
    compact_changes,
    install_change_tracking,
    pending_tracking,
)
from vorpal.plateforme.audit.schema import LATEST_TENANT_VERSION, MODULE_NAME, apply_schema
from vorpal.plateforme.control.models import Entreprise

OpenEngine = Callable[["TenantRef"], Engine]

_URL_SECRET = re.compile(r"(?<=://)[^/@\s]*@")
_PASSWORD = re.compile(r"(?i)password\s*[=:]\s*\S+")


@dataclass(frozen=True)
class TenantRef:
    entreprise_id: str
    slug: str
    nom_base: str | None
    token: str | None
    etat_provisionnement: str


@dataclass
class TenantReport:
    slug: str
    outcome: str  # migrated | already_current | would_migrate | compacted | would_compact | skipped | failed
    version_before: int | None = None
    version_after: int | None = None
    entities: dict[str, str] = field(default_factory=dict)
    detail: str = ""

    def line(self) -> str:
        entities = ", ".join(f"{k}={v}" for k, v in sorted(self.entities.items())) or "-"
        versions = f"v{self.version_before}->v{self.version_after}"
        return f"{self.slug:<24} {self.outcome:<16} {versions:<9} {entities}  {self.detail}".rstrip()


def scrub(message: str, limit: int = 300) -> str:
    """Retire d'un message d'erreur ce qui ressemble à un identifiant de connexion."""
    cleaned = _PASSWORD.sub("password=***", _URL_SECRET.sub("***@", message))
    return cleaned.replace("\n", " ")[:limit]


def list_tenants(control: Engine, only: Sequence[str] | None = None) -> list[TenantRef]:
    with Session(control) as session:
        stmt = select(
            Entreprise.id,
            Entreprise.slug,
            Entreprise.nom_base,
            Entreprise.identifiants_chiffres,
            Entreprise.etat_provisionnement,
        ).order_by(Entreprise.slug)
        if only:
            stmt = stmt.where(Entreprise.slug.in_(list(only)))
        return [
            TenantRef(r.id, r.slug, r.nom_base, r.identifiants_chiffres, r.etat_provisionnement)
            for r in session.execute(stmt)
        ]


def _usable(ref: TenantRef) -> str | None:
    if ref.etat_provisionnement != "termine":
        return f"provisionnement non terminé ({ref.etat_provisionnement})"
    if not ref.nom_base or not ref.token:
        return "base ou identifiants absents"
    return None


def _version(engine: Engine) -> int:
    try:
        return SchemaMigrationManager(engine).get_version(MODULE_NAME)
    except Exception:  # base sans table de versions : version 0
        return 0


def _for_each(
    control: Engine,
    open_engine: OpenEngine,
    only: Sequence[str] | None,
    work: Callable[[TenantRef, Engine], TenantReport],
) -> list[TenantReport]:
    reports: list[TenantReport] = []
    requested = set(only or ())
    refs = list_tenants(control, only)
    for slug in sorted(requested - {r.slug for r in refs}):
        reports.append(TenantReport(slug, "failed", detail="entreprise inconnue"))
    for ref in refs:
        why = _usable(ref)
        if why is not None:
            reports.append(TenantReport(ref.slug, "skipped", detail=why))
            continue
        engine: Engine | None = None
        try:
            engine = open_engine(ref)
            reports.append(work(ref, engine))
        except Exception as exc:  # un échec n'arrête pas les autres entreprises
            reports.append(
                TenantReport(ref.slug, "failed", detail=scrub(f"{type(exc).__name__}: {exc}"))
            )
        finally:
            if engine is not None:
                engine.dispose()
    return reports


def migrate_tenants(
    control: Engine,
    open_engine: OpenEngine,
    *,
    only: Sequence[str] | None = None,
    dry_run: bool = False,
) -> list[TenantReport]:
    """Met chaque base d'entreprise au schéma Plateforme courant et y pose le suivi des changements."""

    def work(ref: TenantRef, engine: Engine) -> TenantReport:
        before = _version(engine)
        if dry_run:
            pending = pending_tracking(engine) if before >= LATEST_TENANT_VERSION else []
            todo = before < LATEST_TENANT_VERSION or bool(pending)
            return TenantReport(
                ref.slug,
                "would_migrate" if todo else "already_current",
                before,
                before,
                {t: "pending" for t in pending},
            )
        apply_schema(engine)
        results = install_change_tracking(engine)
        after = _version(engine)
        changed = before < LATEST_TENANT_VERSION or any(r.status == "installed" for r in results)
        return TenantReport(
            ref.slug,
            "migrated" if changed else "already_current",
            before,
            after,
            {r.entity_type: r.status + (f"({r.backfilled})" if r.backfilled else "") for r in results},
        )

    return _for_each(control, open_engine, only, work)


def compact_tenants(
    control: Engine,
    open_engine: OpenEngine,
    *,
    retention: timedelta,
    only: Sequence[str] | None = None,
    dry_run: bool = False,
) -> list[TenantReport]:
    """Compacte le journal de chaque entreprise (rétention des marqueurs de suppression en paramètre)."""

    def work(ref: TenantRef, engine: Engine) -> TenantReport:
        version = _version(engine)
        if version < LATEST_TENANT_VERSION:
            return TenantReport(
                ref.slug, "skipped", version, version, detail="schéma en retard : migrer d'abord"
            )
        if dry_run:
            return TenantReport(ref.slug, "would_compact", version, version)
        report = compact_changes(engine, retention=retention)
        return TenantReport(
            ref.slug,
            "compacted",
            version,
            version,
            {"superseded": str(report.superseded_removed), "purged": str(report.entities_purged)},
            f"horizon={report.horizon} head={report.head} restant={report.remaining}",
        )

    return _for_each(control, open_engine, only, work)


def exit_code(reports: Sequence[TenantReport]) -> int:
    """0 si aucune entreprise n'a échoué ; 1 sinon (relancer reprend sur les restantes)."""
    return 1 if any(r.outcome == "failed" for r in reports) else 0
