"""Colonnes de synchronisation (D3) cote SQL : incrementation atomique, garde de version, suppression logique."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, cast

from sqlalchemy import select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.orm import Session

from vorpal.modules.ventes.domain.errors import SalesNotFoundError
from vorpal.modules.ventes.ports.versioning import EntityMeta, VersionConflictError


def _now() -> datetime:
    return datetime.now(UTC)


def meta_of(row: Any) -> EntityMeta:
    updated = row.updated_at
    if updated.tzinfo is None:  # SQLite restitue des datetimes naifs (toujours UTC ici)
        updated = updated.replace(tzinfo=UTC)
    deleted = row.deleted_at
    if deleted is not None and deleted.tzinfo is None:
        deleted = deleted.replace(tzinfo=UTC)
    return EntityMeta(version=int(row.version), updated_at=updated, deleted_at=deleted)


def read_meta(session: Session, model: Any, entity_id: str, *, include_deleted: bool = False) -> EntityMeta | None:
    """Lit les metadonnees directement en base (jamais depuis un objet en cache de session)."""
    stmt = select(model.version, model.updated_at, model.deleted_at).where(model.id == entity_id)
    row = session.execute(stmt.execution_options(populate_existing=True)).first()
    if row is None:
        return None
    meta = meta_of(row)
    if meta.deleted_at is not None and not include_deleted:
        return None
    return meta


def bump_version(session: Session, model: Any, entity_id: str) -> None:
    """Incremente `version` et rafraichit `updated_at` (une instruction UPDATE, donc atomique)."""
    session.execute(
        update(model)
        .where(model.id == entity_id)
        .values(version=model.version + 1, updated_at=_now())
        .execution_options(synchronize_session="fetch")
    )


def guarded_update(
    session: Session,
    model: Any,
    entity_id: str,
    expected_version: int | None,
    *,
    kind: str,
    delete: bool = False,
) -> EntityMeta:
    """`UPDATE ... WHERE id AND version = :v AND deleted_at IS NULL` : verrouille la ligne et incremente.

    Sous PostgreSQL, un second ecrivain concurrent attend le verrou puis reevalue le `WHERE` : il voit la
    nouvelle version et obtient zero ligne -> `VersionConflictError`. Aucune comparaison en memoire.
    """
    now = _now()
    values: dict[str, Any] = {"version": model.version + 1, "updated_at": now}
    if delete:
        values["deleted_at"] = now
    stmt = update(model).where(model.id == entity_id, model.deleted_at.is_(None))
    if expected_version is not None:
        stmt = stmt.where(model.version == expected_version)
    result = session.execute(stmt.values(**values).execution_options(synchronize_session="fetch"))
    if cast("CursorResult[Any]", result).rowcount == 1:
        meta = read_meta(session, model, entity_id, include_deleted=True)
        if meta is None:  # la ligne vient d'etre mise a jour dans cette transaction : cas impossible
            raise SalesNotFoundError(f"{kind} introuvable : '{entity_id}'.")
        return meta
    current = read_meta(session, model, entity_id)
    if current is None:
        raise SalesNotFoundError(f"{kind} introuvable : '{entity_id}'.")
    raise VersionConflictError(
        f"{kind} '{entity_id}' modifie entre-temps (version courante {current.version}).",
        current_version=current.version,
    )
