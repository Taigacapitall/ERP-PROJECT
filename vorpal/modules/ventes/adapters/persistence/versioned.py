"""Magasins versionnes (D3) : creation par identifiant client, ecriture gardee par version, suppression logique."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, Generic, Protocol, TypeVar

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from vorpal.modules.ventes.adapters.persistence.memory_repositories import InMemorySalesStore
from vorpal.modules.ventes.adapters.persistence.models import (
    CustomerModel,
    PaymentModel,
    SalesInvoiceModel,
)
from vorpal.modules.ventes.adapters.persistence.sql_repositories import (
    SqlCustomerRepository,
    SqlInvoiceRepository,
    SqlPaymentRepository,
)
from vorpal.modules.ventes.adapters.persistence.sync import guarded_update, read_meta
from vorpal.modules.ventes.domain.errors import SalesNotFoundError
from vorpal.modules.ventes.ports.versioning import (
    DuplicateIdError,
    EntityMeta,
    VersionConflictError,
    VersionedRepositories,
    VersionedStore,
)

T = TypeVar("T")
T_contra = TypeVar("T_contra", contravariant=True)


class _Writer(Protocol[T_contra]):
    def write(self, entity: T_contra) -> None: ...

    def insert(self, entity: T_contra) -> None: ...


class SqlVersionedStore(VersionedStore[T], Generic[T]):
    def __init__(
        self,
        session: Session,
        model: Any,
        kind: str,
        writer: _Writer[T],
        entity_id: Callable[[T], str],
    ) -> None:
        self._session = session
        self._model = model
        self._kind = kind
        self._writer = writer
        self._entity_id = entity_id

    def get_meta(self, entity_id: str) -> EntityMeta | None:
        return read_meta(self._session, self._model, entity_id)

    def insert_new(self, entity: T) -> EntityMeta:
        entity_id = self._entity_id(entity)
        if read_meta(self._session, self._model, entity_id, include_deleted=True) is not None:
            raise DuplicateIdError(f"Identifiant deja utilise : '{entity_id}'.")
        try:
            self._writer.insert(entity)
        except IntegrityError as exc:
            # Course : un autre ecrivain a valide le meme identifiant entre le controle et l'insertion.
            raise DuplicateIdError(f"Identifiant deja utilise : '{entity_id}'.") from exc
        meta = read_meta(self._session, self._model, entity_id)
        if meta is None:
            raise SalesNotFoundError(f"{self._kind} introuvable : '{entity_id}'.")
        return meta

    def save_if_version(self, entity: T, expected_version: int) -> EntityMeta:
        entity_id = self._entity_id(entity)
        guarded_update(self._session, self._model, entity_id, expected_version, kind=self._kind)
        self._writer.write(entity)
        meta = read_meta(self._session, self._model, entity_id)
        if meta is None:
            raise SalesNotFoundError(f"{self._kind} introuvable : '{entity_id}'.")
        return meta

    def soft_delete(self, entity_id: str, expected_version: int | None = None) -> EntityMeta:
        return guarded_update(
            self._session, self._model, entity_id, expected_version, kind=self._kind, delete=True
        )


def sql_versioned(session: Session) -> VersionedRepositories:
    """Magasins versionnes lies a la session (donc a la transaction) de l'unite de travail."""
    return VersionedRepositories(
        customers=SqlVersionedStore(
            session, CustomerModel, "Client", SqlCustomerRepository(session), lambda c: c.id
        ),
        payments=SqlVersionedStore(
            session, PaymentModel, "Paiement", SqlPaymentRepository(session), lambda p: p.id
        ),
        invoices=SqlVersionedStore(
            session, SalesInvoiceModel, "Facture", SqlInvoiceRepository(session), lambda i: i.id
        ),
    )


class InMemoryVersionedStore(VersionedStore[T], Generic[T]):
    def __init__(
        self, store: InMemorySalesStore, kind: str, label: str, attr: str, entity_id: Callable[[T], str]
    ) -> None:
        self._store = store
        self._kind = kind
        self._label = label
        self._attr = attr
        self._entity_id = entity_id

    def _items(self) -> dict[str, T]:
        items: dict[str, T] = getattr(self._store, self._attr)
        return items

    def get_meta(self, entity_id: str) -> EntityMeta | None:
        if entity_id not in self._items():
            return None
        return self._store.meta.get((self._kind, entity_id)) or self._store.touch(self._kind, entity_id, False)

    def insert_new(self, entity: T) -> EntityMeta:
        entity_id = self._entity_id(entity)
        if entity_id in self._items() or (self._kind, entity_id) in self._store.meta:
            raise DuplicateIdError(f"Identifiant deja utilise : '{entity_id}'.")
        self._items()[entity_id] = entity
        return self._store.touch(self._kind, entity_id, False)

    def _guard(self, entity_id: str, expected: int | None) -> EntityMeta:
        current = self.get_meta(entity_id)
        if current is None:
            raise SalesNotFoundError(f"{self._label} introuvable : '{entity_id}'.")
        if expected is not None and current.version != expected:
            raise VersionConflictError(
                f"{self._label} '{entity_id}' modifie entre-temps (version courante {current.version}).",
                current_version=current.version,
            )
        return current

    def save_if_version(self, entity: T, expected_version: int) -> EntityMeta:
        entity_id = self._entity_id(entity)
        self._guard(entity_id, expected_version)
        self._items()[entity_id] = entity
        return self._store.touch(self._kind, entity_id, True)

    def soft_delete(self, entity_id: str, expected_version: int | None = None) -> EntityMeta:
        current = self._guard(entity_id, expected_version)
        del self._items()[entity_id]
        now = datetime.now(UTC)
        meta = EntityMeta(version=current.version + 1, updated_at=now, deleted_at=now)
        self._store.meta[(self._kind, entity_id)] = meta
        return meta


def memory_versioned(store: InMemorySalesStore) -> VersionedRepositories:
    return VersionedRepositories(
        customers=InMemoryVersionedStore(store, "customer", "Client", "customers", lambda c: c.id),
        payments=InMemoryVersionedStore(store, "payment", "Paiement", "payments", lambda p: p.id),
        invoices=InMemoryVersionedStore(store, "invoice", "Facture", "invoices", lambda i: i.id),
    )
