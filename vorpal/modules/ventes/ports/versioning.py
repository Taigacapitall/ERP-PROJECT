"""Port de versionnement (D3) : concurrence optimiste, creation par identifiant client, suppression logique.

Les ports existants (`ports/repositories.py`) ne changent pas : ce port les complete pour les trois
entites synchronisables (clients, paiements, factures dont les brouillons).
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Generic, TypeVar

from vorpal.core.errors import ConflictError
from vorpal.modules.ventes.domain.customers import Customer
from vorpal.modules.ventes.domain.errors import SalesConflictError
from vorpal.modules.ventes.domain.invoices import SalesInvoice
from vorpal.modules.ventes.domain.payments import Payment

T = TypeVar("T")

#: Version d'une entite fraichement creee.
INITIAL_VERSION = 1


class VersionConflictError(ConflictError):
    """La version fournie n'est plus la version courante (modification concurrente)."""

    def __init__(self, message: str, *, current_version: int) -> None:
        super().__init__(message, code="version_conflict")
        self.current_version = current_version


class DuplicateIdError(SalesConflictError):
    """Un identifiant fourni par le client est deja utilise (y compris par une entite supprimee)."""

    def __init__(self, message: str) -> None:
        super().__init__(message, code="duplicate_id")


@dataclass(frozen=True)
class EntityMeta:
    """Metadonnees de synchronisation d'une entite."""

    version: int
    updated_at: datetime
    deleted_at: datetime | None = None


class MetaCapture:
    """Recoit les metadonnees ecrites par un cas d'usage (version dans la meme transaction que l'ecriture).

    Passe en parametre optionnel `capture=` aux services : evite une relecture hors transaction, qui
    pourrait renvoyer un ETag plus recent que les donnees effectivement retournees.
    """

    def __init__(self) -> None:
        self.meta: EntityMeta | None = None


@dataclass(frozen=True)
class Versioned(Generic[T]):
    """Une entite et ses metadonnees (ETag = f(version))."""

    entity: T
    meta: EntityMeta


class VersionedStore(ABC, Generic[T]):
    """Operations versionnees pour un type d'entite. Toutes s'executent dans la transaction courante."""

    @abstractmethod
    def get_meta(self, entity_id: str) -> EntityMeta | None:
        """Metadonnees d'une entite vivante ; `None` si absente ou supprimee logiquement."""

    @abstractmethod
    def insert_new(self, entity: T) -> EntityMeta:
        """Insere une nouvelle entite ; `DuplicateIdError` si l'identifiant existe (meme supprime)."""

    @abstractmethod
    def save_if_version(self, entity: T, expected_version: int) -> EntityMeta:
        """Enregistre `entity` seulement si la version courante vaut `expected_version`.

        Atomique au niveau de la persistance. Leve `VersionConflictError` (version differente) ou
        `SalesNotFoundError` (absente / supprimee). Retourne les metadonnees apres ecriture.
        """

    @abstractmethod
    def soft_delete(self, entity_id: str, expected_version: int | None = None) -> EntityMeta:
        """Suppression logique (`deleted_at`) ; version incrementee ; l'identifiant reste reserve."""


@dataclass(frozen=True)
class VersionedRepositories:
    """Les trois magasins versionnes d'une unite de travail (clients, paiements, factures)."""

    customers: VersionedStore[Customer]
    payments: VersionedStore[Payment]
    invoices: VersionedStore[SalesInvoice]


def store_of(uow: object, name: str) -> VersionedStore[Any] | None:
    """Magasin versionne `name` ("customers", "payments", "invoices") d'une unite de travail.

    `None` pour une unite de travail anterieure a D3 (doublures de test, adaptateurs externes) : les
    services retombent alors sur le chemin historique, sans garde de version.
    """
    repos = getattr(uow, "versioned", None)
    store = getattr(repos, name, None) if repos is not None else None
    return store if isinstance(store, VersionedStore) else None


def insert(
    store: VersionedStore[T] | None,
    legacy_save: Callable[[T], None],
    entity: T,
    capture: MetaCapture | None,
) -> None:
    """Creation : insertion stricte (identifiant unique) si le magasin existe, sinon `save` historique."""
    if store is None:
        legacy_save(entity)
        return
    meta = store.insert_new(entity)
    if capture is not None:
        capture.meta = meta


def persist(
    store: VersionedStore[T] | None,
    legacy_save: Callable[[T], None],
    entity: T,
    entity_id: str,
    expected_version: int | None,
    capture: MetaCapture | None,
) -> None:
    """Ecrit `entity` : garde de version si `expected_version` est fourni, sinon chemin historique.

    Dans les deux cas la version est incrementee (repositories SQL et memoire) ; seule la garde refuse
    une ecriture obsolete.
    """
    meta: EntityMeta | None = None
    if store is not None and expected_version is not None:
        meta = store.save_if_version(entity, expected_version)
    else:
        if expected_version is not None:
            raise VersionConflictError(
                "Concurrence optimiste indisponible pour cette unite de travail.", current_version=-1
            )
        legacy_save(entity)
        if store is not None:
            meta = store.get_meta(entity_id)
    if capture is not None:
        capture.meta = meta
