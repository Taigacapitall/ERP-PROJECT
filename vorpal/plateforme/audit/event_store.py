"""Magasin d'événements SQL (brique G1) : implémente l'``EventStore`` du Core (inchangé).

Même contrat que ``InMemoryEventStore`` : republier un événement de même identifiant ne le stocke pas
deux fois ; ``list_events`` renvoie l'ordre d'ajout. Le ``payload`` est stocké en JSON canonique
(valeurs non JSON relues sous forme de texte).
"""

from __future__ import annotations

import json
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.engine import Engine

from vorpal.core.events import Event, EventStore
from vorpal.plateforme.audit.schema import EventRow


class SqlEventStore(EventStore):
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def append(self, event: Event) -> None:
        values = {
            "id": event.id, "type": event.type,
            "payload": json.dumps(event.payload, sort_keys=True, ensure_ascii=False, default=str),
            "survenu_le": event.occurred_at.isoformat(),
            "correlation_id": event.correlation_id, "source_module": event.source_module,
        }
        with self._engine.begin() as conn:
            if self._engine.dialect.name == "postgresql":
                conn.execute(pg_insert(EventRow).values(**values).on_conflict_do_nothing())
            else:
                conn.execute(sqlite_insert(EventRow).values(**values).on_conflict_do_nothing())

    def list_events(self, event_type: str | None = None) -> list[Event]:
        stmt = select(EventRow).order_by(EventRow.seq)
        if event_type is not None:
            stmt = stmt.where(EventRow.type == event_type)
        with self._engine.connect() as conn:
            rows = conn.execute(stmt).all()
        return [
            Event(
                type=r.type, payload=json.loads(r.payload), id=r.id,
                occurred_at=datetime.fromisoformat(r.survenu_le),
                correlation_id=r.correlation_id, source_module=r.source_module,
            )
            for r in rows
        ]
