"""Ports de lecture pagines (D3) : listes par curseur, filtres types et tri sur colonnes autorisees.

Contrat volontairement a base de types simples (str, int, date, datetime, bool, tuples) : la Plateforme
ne peut pas importer ce module (regle R1/R2) ; elle l'appelle donc par typage structurel.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Generic, TypeVar

from vorpal.core import Money
from vorpal.modules.ventes.domain.customers import Customer
from vorpal.modules.ventes.domain.invoices import SalesInvoice
from vorpal.modules.ventes.domain.orders import SalesOrder
from vorpal.modules.ventes.domain.payments import Payment
from vorpal.modules.ventes.domain.quotes import Quote
from vorpal.modules.ventes.ports.versioning import Versioned

T = TypeVar("T")

#: Bornes de pagination (cahier v1.1 §5.5) ; la Plateforme les reprend a l'identique.
DEFAULT_LIMIT = 50
MAX_LIMIT = 200
#: Nombre maximal de valeurs d'un filtre `in`.
MAX_IN_VALUES = 50

#: Types de champs : id, string, enum, date, datetime, bool.
KIND_ID = "id"
KIND_STRING = "string"
KIND_ENUM = "enum"
KIND_DATE = "date"
KIND_DATETIME = "datetime"
KIND_BOOL = "bool"

OP_EQ = "eq"
OP_NE = "ne"
OP_IN = "in"
OP_CONTAINS = "contains"
OP_STARTSWITH = "startswith"
OP_GT = "gt"
OP_GTE = "gte"
OP_LT = "lt"
OP_LTE = "lte"

FilterValue = str | bool | date | datetime | tuple[str, ...]
KeyValue = str | bool | date | datetime


@dataclass(frozen=True)
class FieldInfo:
    """Champ interrogeable : type, operateurs autorises et possibilite de tri."""

    name: str
    kind: str
    ops: frozenset[str]
    sortable: bool = False
    choices: tuple[str, ...] = ()


@dataclass(frozen=True)
class ListedItem(Generic[T]):
    """Un element de liste, ses metadonnees et sa cle de pagination (valeurs de tri + identifiant)."""

    versioned: Versioned[T]
    key: tuple[KeyValue, ...]


@dataclass(frozen=True)
class ListResult(Generic[T]):
    items: tuple[ListedItem[T], ...]
    has_more: bool


class ListQueries(ABC, Generic[T]):
    """Lecture paginee d'une ressource. Aucune requete N+1 ; SQL toujours parametre."""

    resource: str
    default_sort: tuple[tuple[str, bool], ...]

    @abstractmethod
    def fields(self) -> Mapping[str, FieldInfo]:
        """Champs filtrables / triables, par nom."""

    @abstractmethod
    def list(
        self,
        *,
        limit: int,
        sort: Sequence[tuple[str, bool]] = (),
        filters: Sequence[tuple[str, str, FilterValue]] = (),
        after: Sequence[KeyValue] | None = None,
        include_deleted: bool = False,
    ) -> ListResult[T]:
        """Une page : `sort` = (champ, decroissant) ; `after` = cle de l'element precedent."""

    @abstractmethod
    def get_versioned(self, entity_id: str) -> Versioned[T] | None:
        """Une entite vivante et ses metadonnees ; `None` si absente ou supprimee."""


@dataclass(frozen=True)
class SalesQueries:
    """Les trois listes synchronisables de Ventes."""

    customers: ListQueries[Customer]
    payments: ListQueries[Payment]
    invoices: ListQueries[SalesInvoice]


@dataclass(frozen=True)
class DocumentQueries:
    """Lectures paginees des devis et des commandes (D5), meme contrat que `SalesQueries`.

    Champs devis : `id number customer_id status currency quote_date valid_until updated_at` ;
    champs commandes : `id number customer_id status currency order_date quote_id updated_at`.
    Tri par defaut : date du document decroissante, puis `id`. `version` est reelle (incrementee a chaque
    sauvegarde) mais les services de devis et de commandes ne la verifient pas en ecriture.
    """

    quotes: ListQueries[Quote]
    orders: ListQueries[SalesOrder]


# ---------------------------------------------------------------------- impayes (D4)
#: Filtres calcules (pas des colonnes) de la liste des impayes : date de reference et echeance depassee.
FILTER_AS_OF = "as_of"
FILTER_OVERDUE = "overdue"


@dataclass(frozen=True)
class UnpaidInvoice:
    """Facture de vente emise dont le solde net est positif, avec les montants calcules (regle D4).

    Memes valeurs que `InvoiceView` de `InvoiceQueryService` : solde net = TTC effectif - avoirs emis -
    encaissements lettres ; `days_overdue` vaut 0 tant que l'echeance n'est pas depassee a `as_of`.
    """

    invoice: SalesInvoice
    customer_name: str
    credited: Money
    paid: Money
    net_due: Money
    days_overdue: int

    @property
    def id(self) -> str:
        return self.invoice.id


#: Lecture paginee des impayes : meme contrat que les autres listes (curseur, filtres, tri autorises).
#: Champs : `id number customer_id status currency invoice_date due_date` + filtres calcules
#: `as_of` (date, `eq`, defaut : aujourd'hui) et `overdue` (bool, `eq` ; vrai = echeance depassee a `as_of`).
#: Tri par defaut : `due_date` croissante (= jours de retard decroissants), puis `id`.
UnpaidQueries = ListQueries[UnpaidInvoice]
