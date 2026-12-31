"""Contrat d'un projecteur (brique F1). La Plateforme n'importe aucun module métier (R1, R2) :
un projecteur reçoit une connexion à la base de l'entreprise et une clé d'entité, et répond ce que
cette entité apporte AUJOURD'HUI aux agrégats. F2 fournit l'implémentation Ventes."""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Protocol
from zoneinfo import ZoneInfo

from sqlalchemy.engine import Connection

#: Fuseau qui fixe le « jour » d'un horodatage (ADR-042). Le changer impose une nouvelle version de projecteur.
REFERENCE_TZ_NAME = "Africa/Lubumbashi"
_REFERENCE_TZ = ZoneInfo(REFERENCE_TZ_NAME)
_CURRENCY = re.compile(r"^[A-Z]{3}$")
_MEASURE = re.compile(r"^[a-z][a-z0-9_.]{0,63}$")
_MAX_AMOUNT = Decimal("1e15")  # marge sous Numeric(20,4) pour les sommes


def reference_day(moment: datetime) -> date:
    """Jour de référence d'un horodatage (naïf = UTC). Une date métier (``date``) se garde telle quelle."""
    aware = moment if moment.tzinfo is not None else moment.replace(tzinfo=UTC)
    return aware.astimezone(_REFERENCE_TZ).date()


@dataclass(frozen=True, order=True)
class EntityKey:
    entity_type: str
    entity_id: str


@dataclass(frozen=True)
class Contribution:
    """Part d'une entité dans un agrégat (mesure, jour, devise, dimension)."""

    measure: str
    day: date
    currency: str
    amount: Decimal
    count: int = 1
    dimension: str = ""

    def __post_init__(self) -> None:
        if not _MEASURE.fullmatch(self.measure):
            raise ValueError("Mesure invalide.")
        if type(self.day) is not date:
            raise TypeError("Le jour doit être une date (utiliser reference_day pour un horodatage).")
        if not _CURRENCY.fullmatch(self.currency):
            raise ValueError("Devise invalide (code à 3 majuscules).")
        if not isinstance(self.amount, Decimal):
            raise TypeError("Un montant est un Decimal, jamais un flottant.")
        if not self.amount.is_finite() or abs(self.amount) >= _MAX_AMOUNT:
            raise ValueError("Montant hors limites.")
        if self.amount != self.amount.quantize(Decimal("0.0001")):
            raise ValueError("Montant à plus de 4 décimales : aucun arrondi silencieux.")
        if len(self.dimension) > 128:
            raise ValueError("Dimension trop longue (128 caractères au plus).")


@dataclass(frozen=True)
class Snapshot:
    """État projeté d'une entité. Vide : entité absente, supprimée ou sans effet.

    ``links`` : autres entités à recalculer quand celle-ci change (ex. factures imputées par un
    paiement). Les liens précédents sont mémorisés : un lien retiré est aussi recalculé."""

    contributions: tuple[Contribution, ...] = ()
    links: tuple[EntityKey, ...] = ()


class Projector(Protocol):
    name: str  # stable, 64 caractères au plus
    version: int  # >= 1 ; toute modification du calcul l'augmente et impose une reconstruction
    entity_types: frozenset[str]  # types du journal des changements (change_entities.json)

    def compute(self, conn: Connection, key: EntityKey) -> Snapshot:
        """LECTURE SEULE, déterministe. Lève une exception si l'entité est illisible (mise de côté)."""
        ...


class ProjectorRegistry:
    def __init__(self, projectors: Iterable[Projector] = ()) -> None:
        self._by_name: dict[str, Projector] = {}
        for projector in projectors:
            self.register(projector)

    def register(self, projector: Projector) -> None:
        if not projector.name or len(projector.name) > 64 or projector.version < 1:
            raise ValueError("Projecteur invalide (nom ou version).")
        if projector.name in self._by_name:
            raise ValueError(f"Projecteur déjà enregistré : {projector.name!r}.")
        self._by_name[projector.name] = projector

    def get(self, name: str) -> Projector | None:
        return self._by_name.get(name)

    def __iter__(self) -> Iterator[Projector]:
        return iter([self._by_name[n] for n in sorted(self._by_name)])

    def __len__(self) -> int:
        return len(self._by_name)


def default_projectors() -> ProjectorRegistry:
    """Projecteurs de production : Ventes (F2), s'il est présent dans le dépôt."""
    from vorpal.plateforme.dashboard.aggregates import (  # évite un cycle
        load_achats_projector,
        load_ventes_projector,
    )

    found = (load_ventes_projector(), load_achats_projector())
    return ProjectorRegistry([projector for projector in found if projector is not None])
