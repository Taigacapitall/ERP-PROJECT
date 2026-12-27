"""Port de lecture des agrégats (F2) : ce qu'une facture ou un paiement apporte aujourd'hui.

Types simples seulement : la Plateforme ne peut pas importer ce module (R1/R2) et l'appelle par
typage structurel.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

#: Facturé brut (factures de vente émises), au jour de la facture.
SALES_HT = "ventes.ca_ht"
SALES_TTC = "ventes.ca_ttc"
#: Avoirs émis, au jour de l'avoir (montants positifs : à soustraire du facturé).
CREDIT_HT = "ventes.avoirs_ht"
CREDIT_TTC = "ventes.avoirs_ttc"
#: Paiements enregistrés (non annulés), au jour du paiement, acomptes compris.
COLLECTED = "ventes.encaissements"
#: Solde ouvert positif (TTC - avoirs - encaissements lettrés), au jour de l'ÉCHÉANCE.
RECEIVABLE = "ventes.creances"


@dataclass(frozen=True)
class SalesFact:
    measure: str
    day: date
    currency: str
    amount: Decimal


@dataclass(frozen=True)
class SalesEffect:
    """``related`` : couples (type, identifiant) à recalculer quand cette entité change."""

    facts: tuple[SalesFact, ...] = ()
    related: tuple[tuple[str, str], ...] = ()


class SalesAggregateReader(ABC):
    @abstractmethod
    def effect(self, entity_type: str, entity_id: str) -> SalesEffect:
        """Lecture seule. Entité absente, supprimée ou sans effet : ``SalesEffect()``."""
