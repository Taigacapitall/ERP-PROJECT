"""Réconciliation des agrégats (F4, ADR-051) : comparaison, alerte, correction par reconstruction.

Chaque nuit, pour chaque entreprise active, TOUT l'historique des agrégats est comparé à un recalcul
global indépendant du projecteur, à la même position du journal D7. La Plateforme n'importe aucun
module (R1, R2) : le recalcul est chargé par son chemin, déduit du catalogue.

Rien ici (journal, métrique, état) ne contient de montant, de date métier ou de nom : des nombres
d'écarts et une empreinte.
"""

from __future__ import annotations

import hashlib
import importlib
import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.engine import Connection
from sqlalchemy.orm import Session

from vorpal.core.db import SchemaMigrationManager
from vorpal.plateforme.audit.schema import LATEST_TENANT_VERSION, MODULE_NAME
from vorpal.plateforme.catalog import load_catalog
from vorpal.plateforme.control.models import Entreprise, ReconciliationEtat
from vorpal.plateforme.dashboard.contract import Projector, ProjectorRegistry
from vorpal.plateforme.dashboard.projector import ProjectionRunner
from vorpal.plateforme.dashboard.schema import Aggregate
from vorpal.plateforme.jobs.context import (
    HandlerRegistry,
    JobContext,
    TaskError,
    TaskInterrupted,
)
from vorpal.plateforme.jobs.scheduler import Schedule, ScheduleDefinition
from vorpal.plateforme.security.clock import as_utc

_log = logging.getLogger("vorpal.plateforme.dashboard.reconcile")

DASHBOARD_RECONCILE = "dashboard.reconcile"
#: 04:00 UTC, après sauvegarde, compactage et vérification de la nuit.
RECONCILE_AT = time(4, 0)
#: Au-delà, une entreprise active sans contrôle abouti est signalée.
OVERDUE_AFTER = timedelta(hours=36)
#: Durée pendant laquelle un écart, même corrigé, reste signalé.
RECENT_GAP = timedelta(hours=24)

OK, FIXED, GAP, PERSISTING, ERROR = "ok", "corrige", "ecart", "persistant", "erreur"
_UNRESOLVED = (GAP, PERSISTING)

Slot = tuple[str, date, str, str]  # (mesure, jour, devise, dimension)
Totals = dict[Slot, tuple[Decimal, int]]
ControlReader = Callable[[Connection], tuple[list[tuple[str, date, str, Decimal, int]], int]]


def load_control_reader(projector_name: str) -> ControlReader | None:
    """Recalcul indépendant du module qui alimente ``projector_name``. ``None`` : aucun."""
    entry = next((e for e in load_catalog() if e.name == projector_name), None)
    if entry is None or entry.is_archived:
        return None
    package = entry.module_path.rpartition(".")[0]
    name = f"{package}.adapters.persistence.control_totals"
    try:
        module = importlib.import_module(name)
    except ModuleNotFoundError as exc:
        if exc.name == name:
            return None
        raise
    reader: ControlReader = module.control_totals
    return reader


@dataclass(frozen=True)
class Comparison:
    differences: int  # cases (mesure, jour, devise) qui diffèrent
    unreadable: int  # pièces que le recalcul ne peut pas compter
    rejects: int  # entités mises de côté par la projection
    fingerprint: str

    @property
    def anomalies(self) -> int:
        return self.differences + self.unreadable + self.rejects


def diff(stored: Totals, expected: Totals) -> list[tuple[Slot, Decimal, int]]:
    """Écart « enregistré moins attendu » de chaque case qui diffère, en ordre stable."""
    nothing = (Decimal("0"), 0)
    found = []
    for slot in sorted(set(stored) | set(expected)):
        have, want = stored.get(slot, nothing), expected.get(slot, nothing)
        if have != want:
            found.append((slot, (have[0] - want[0]).quantize(Decimal("0.0001")), have[1] - want[1]))
    return found


def compare(runner: ProjectionRunner, projector: str, reader: ControlReader) -> Comparison:
    """Agrégats et sources lus dans UNE transaction, à la même position du journal. Rien n'est écrit."""
    a = Aggregate
    with runner.consistent_position() as (conn, rejects):
        stored: Totals = {
            (r.mesure, r.jour, r.devise, r.dimension): (r.montant, r.nombre)
            for r in conn.execute(
                select(a.mesure, a.jour, a.devise, a.dimension, a.montant, a.nombre).where(
                    a.projecteur == projector
                )
            )
        }
        rows, unreadable = reader(conn)
    expected: Totals = {(m, d, c, ""): (amount, count) for m, d, c, amount, count in rows}
    found = diff(stored, expected)
    text = repr([(m, d.isoformat(), c, x, str(amount), count) for (m, d, c, x), amount, count in found])
    text += f"|{unreadable}|{rejects}"
    return Comparison(len(found), unreadable, rejects, hashlib.sha256(text.encode()).hexdigest())


# -- état (base de contrôle) ---------------------------------------------------------------------
def _record(
    ctx: JobContext, projector: str, status: str, found: Comparison | None = None
) -> None:
    now = as_utc(ctx.clock())
    company = ctx.task.entreprise_id
    assert company is not None
    with Session(ctx.control) as db:
        row = db.get(ReconciliationEtat, (company, projector))
        if row is None:
            row = ReconciliationEtat(entreprise_id=company, projecteur=projector)
            db.add(row)
        row.statut = status
        row.tente_le = now
        if found is not None:
            row.ecarts = found.anomalies
            row.empreinte = found.fingerprint if found.anomalies else None
            if found.anomalies:
                row.dernier_ecart_le = now
        elif row.ecarts is None:
            row.ecarts = 0
        if status in (OK, FIXED, PERSISTING):
            row.verifie_le = now  # « contrôle abouti »
        db.commit()


def _known_gap(ctx: JobContext, projector: str) -> str | None:
    with Session(ctx.control) as db:
        row = db.get(ReconciliationEtat, (ctx.task.entreprise_id, projector))
        return row.empreinte if row is not None and row.statut == PERSISTING else None


# -- tâche G2 ------------------------------------------------------------------------------------
def _reconcile(ctx: JobContext, runner: ProjectionRunner, name: str, reader: ControlReader) -> str:
    runner.run()  # rattrapage ; ce qui arrive ensuite est appliqué dans la transaction de comparaison
    found = compare(runner, name, reader)
    if not found.anomalies:
        _record(ctx, name, OK, found)
        return OK
    _log.error(
        "Réconciliation %s : %d case(s) en écart, %d pièce(s) illisible(s), %d rejet(s).",
        name, found.differences, found.unreadable, found.rejects,
    )
    # Écart identique à celui qu'une reconstruction n'a déjà pas corrigé : on alerte, on ne boucle pas.
    if found.differences and _known_gap(ctx, name) != found.fingerprint:
        _record(ctx, name, GAP, found)  # visible même si la reconstruction meurt en route
        ctx.check_stop()
        runner.rebuild()
        runner.run()
        after = compare(runner, name, reader)
        if not after.anomalies:
            _record(ctx, name, FIXED, after)
            _log.warning("Réconciliation %s : écart corrigé par reconstruction.", name)
            return FIXED
        found = after
    _record(ctx, name, PERSISTING, found)
    _log.error("Réconciliation %s : écart persistant, intervention nécessaire.", name)
    return PERSISTING


def _execute(ctx: JobContext, projectors: ProjectorRegistry) -> Mapping[str, int]:
    with Session(ctx.control) as db:
        maintenance = db.execute(
            select(Entreprise.maintenance).where(Entreprise.id == ctx.task.entreprise_id)
        ).scalar_one_or_none()
    if maintenance:  # base en cours de migration ; le retard sera signalé s'il dure
        return {"maintenance": 1}
    checked = {OK: 0, FIXED: 0, PERSISTING: 0}
    failures: list[str] = []
    with ctx.tenant_engine() as engine:
        try:
            version = SchemaMigrationManager(engine).get_version(MODULE_NAME)
        except Exception:
            version = 0
        if version < LATEST_TENANT_VERSION:
            raise TaskError(
                f"Schéma Plateforme en retard (v{version}) : lancer la migration des entreprises.",
                code="tenant_schema_outdated",
            )
        for projector in projectors:
            ctx.check_stop()
            try:
                checked[_one(ctx, engine, projector)] += 1
            except TaskInterrupted:
                raise
            except Exception as exc:
                failures.append(f"{projector.name} ({type(exc).__name__})")
                _log.error("Réconciliation %s en échec (%s).", projector.name, type(exc).__name__)
                _record(ctx, projector.name, ERROR)
    if failures:
        raise TaskError("Réconciliation en échec : " + ", ".join(failures), code="reconcile_failed")
    return {"conformes": checked[OK], "corrigees": checked[FIXED], "persistantes": checked[PERSISTING]}


def _one(ctx: JobContext, engine: object, projector: Projector) -> str:
    reader = load_control_reader(projector.name)
    if reader is None:  # un projecteur sans contrôle indépendant ne doit pas passer pour vérifié
        raise TaskError(f"Aucun recalcul de contrôle pour {projector.name}.")
    runner = ProjectionRunner(engine, projector, clock=ctx.clock, check=ctx.check_stop)  # type: ignore[arg-type]
    return _reconcile(ctx, runner, projector.name, reader)


def register_reconcile(registry: HandlerRegistry, projectors: ProjectorRegistry) -> None:
    registry.register(DASHBOARD_RECONCILE, lambda ctx: _execute(ctx, projectors))


def reconcile_schedules(projectors: ProjectorRegistry) -> list[ScheduleDefinition]:
    if not len(projectors):
        return []
    return [
        ScheduleDefinition(
            DASHBOARD_RECONCILE, DASHBOARD_RECONCILE, "par_entreprise", Schedule(daily_at=RECONCILE_AT)
        )
    ]


# -- surveillance (métriques et alertes) ---------------------------------------------------------
@dataclass(frozen=True)
class ReconcileSummary:
    unresolved: int  # entreprises avec un écart non corrigé
    failing: int  # entreprises dont le dernier contrôle a échoué
    recent_gaps: int  # entreprises avec un écart (corrigé ou non) depuis 24 h
    overdue: int  # entreprises sans contrôle abouti depuis 36 h


def reconcile_summary(
    db: Session, now: datetime, projectors: tuple[str, ...] = ("ventes", "achats")
) -> ReconcileSummary:
    """Totaux sur les entreprises actives et provisionnées, sans aucune identité."""
    now = as_utc(now)
    companies = db.execute(
        select(Entreprise.id, Entreprise.cree_le).where(
            Entreprise.statut == "active", Entreprise.etat_provisionnement == "termine"
        )
    ).all()
    rows = {(r.entreprise_id, r.projecteur): r for r in db.scalars(select(ReconciliationEtat))}
    unresolved: set[str] = set()
    failing: set[str] = set()
    recent: set[str] = set()
    overdue: set[str] = set()
    for ident, created in companies:
        for name in projectors:
            row = rows.get((ident, name))
            since = row.verifie_le if row is not None and row.verifie_le is not None else created
            if now - as_utc(since) > OVERDUE_AFTER:
                overdue.add(ident)
            if row is None:
                continue
            if row.statut in _UNRESOLVED:
                unresolved.add(ident)
            if row.statut == ERROR:
                failing.add(ident)
            if row.dernier_ecart_le is not None and now - as_utc(row.dernier_ecart_le) <= RECENT_GAP:
                recent.add(ident)
    return ReconcileSummary(len(unresolved), len(failing), len(recent), len(overdue))
