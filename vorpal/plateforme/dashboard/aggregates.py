"""Agrégats Ventes (F2) : projecteur branché sur le cadre F1 et lectures pour le tableau de bord.

La Plateforme n'importe aucun module (R1, R2) : la lecture des faits de vente est chargée par son
chemin, déduit du catalogue des modules. Jour et devise : jamais d'addition entre devises.
"""

from __future__ import annotations

import importlib
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.engine import Connection

from vorpal.plateforme.catalog import load_catalog
from vorpal.plateforme.dashboard.contract import Contribution, EntityKey, Snapshot
from vorpal.plateforme.dashboard.schema import Aggregate

PROJECTOR_NAME = "ventes"
_READER_SUFFIX = ".adapters.persistence.aggregates"

SALES_HT = "ventes.ca_ht"
SALES_TTC = "ventes.ca_ttc"
CREDIT_HT = "ventes.avoirs_ht"
CREDIT_TTC = "ventes.avoirs_ttc"
COLLECTED = "ventes.encaissements"
RECEIVABLE = "ventes.creances"
MEASURES = (SALES_HT, SALES_TTC, CREDIT_HT, CREDIT_TTC, COLLECTED, RECEIVABLE)

#: Tranches d'ancienneté : (code, jours de retard maximum). ``None`` : sans limite.
AGING_BUCKETS: tuple[tuple[str, int | None], ...] = (
    ("non_echu", 0),
    ("1_30", 30),
    ("31_60", 60),
    ("61_90", 90),
    ("plus_90", None),
)


class VentesProjector:
    name = PROJECTOR_NAME
    version = 1
    entity_types = frozenset({"invoice", "payment"})

    def __init__(self, reader_factory: Callable[[Connection], Any]) -> None:
        self._reader = reader_factory

    def compute(self, conn: Connection, key: EntityKey) -> Snapshot:
        effect = self._reader(conn).effect(key.entity_type, key.entity_id)
        return Snapshot(
            contributions=tuple(
                Contribution(f.measure, f.day, f.currency, f.amount) for f in effect.facts
            ),
            links=tuple(EntityKey(kind, ident) for kind, ident in effect.related),
        )


def _reader_module(name: str) -> Any:
    """``None`` si le module est absent ou archivé. Toute autre erreur d'import remonte."""
    entry = next((e for e in load_catalog() if e.name == name), None)
    if entry is None or entry.is_archived:
        return None
    package = entry.module_path.rpartition(".")[0]
    try:
        return importlib.import_module(f"{package}{_READER_SUFFIX}")
    except ModuleNotFoundError as exc:
        if exc.name is not None and package.startswith(exc.name):  # le module lui-même manque
            return None
        raise


def load_ventes_projector() -> VentesProjector | None:
    module = _reader_module(PROJECTOR_NAME)
    return None if module is None else VentesProjector(module.build_sales_aggregate_reader)


class AchatsProjector(VentesProjector):
    """Dettes fournisseurs (I1) : même cadre, autre lecteur."""

    name = "achats"
    version = 1
    entity_types = frozenset({"supplier_invoice"})


def load_achats_projector() -> AchatsProjector | None:
    module = _reader_module(AchatsProjector.name)
    return None if module is None else AchatsProjector(module.build_payable_reader)


# -- lectures (pour F3 et F4) ----------------------------------------------------------------
@dataclass(frozen=True)
class DailyTotal:
    day: date
    currency: str
    amount: Decimal
    count: int


@dataclass(frozen=True)
class AgingBucket:
    currency: str
    bucket: str
    amount: Decimal
    count: int


def daily_totals(conn: Connection, measure: str, start: date, end: date) -> list[DailyTotal]:
    """Totaux par jour et par devise, bornes comprises. Pour les créances, le jour est l'échéance."""
    if measure not in MEASURES:
        raise ValueError(f"Mesure inconnue : {measure!r}.")
    a = Aggregate
    rows = conn.execute(
        select(a.jour, a.devise, a.montant, a.nombre)
        .where(a.projecteur == PROJECTOR_NAME, a.mesure == measure, a.jour.between(start, end))
        .order_by(a.jour, a.devise)
    )
    return [DailyTotal(r.jour, r.devise, r.montant, r.nombre) for r in rows]


def _bucket(days_late: int) -> str:
    return next(code for code, limit in AGING_BUCKETS if limit is None or days_late <= limit)


def receivables_aging(conn: Connection, as_of: date) -> list[AgingBucket]:
    """Soldes ouverts ACTUELS classés par retard à la date ``as_of``.

    Ce n'est pas la situation historique à cette date : un paiement reçu depuis est déjà déduit.
    Seules les tranches non vides sont rendues.
    """
    a = Aggregate
    rows = conn.execute(
        select(a.jour, a.devise, a.montant, a.nombre).where(
            a.projecteur == PROJECTOR_NAME, a.mesure == RECEIVABLE
        )
    )
    totals: dict[tuple[str, str], tuple[Decimal, int]] = {}
    for row in rows:
        slot = (row.devise, _bucket((as_of - row.jour).days))
        amount, count = totals.get(slot, (Decimal("0.0000"), 0))
        totals[slot] = (amount + row.montant, count + row.nombre)
    order = [code for code, _ in AGING_BUCKETS]
    return [
        AgingBucket(currency, bucket, *totals[currency, bucket])
        for currency, bucket in sorted(totals, key=lambda s: (s[0], order.index(s[1])))
    ]
