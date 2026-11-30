"""Tests de la brique G1 : magasin d'événements SQL branché sur l'EventBus du Core."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from sqlalchemy.engine import Engine

from vorpal.core.contracts.events import EVENT_HANDLER_FAILED
from vorpal.core.events import Event, EventBus
from vorpal.plateforme.audit.event_store import SqlEventStore
from vorpal.plateforme.audit.schema import apply_schema


@pytest.fixture
def store(engine: Engine) -> SqlEventStore:
    apply_schema(engine)
    return SqlEventStore(engine)


def _event(kind: str = "invoice.issued", **kwargs: object) -> Event:
    return Event(type=kind, payload={"montant": "100.00", "ville": "Lubumbashi"},
                 occurred_at=datetime(2026, 11, 29, 8, 0, 5, 42, tzinfo=UTC), **kwargs)  # type: ignore[arg-type]


def test_append_and_list_keep_order_and_all_fields(store: SqlEventStore) -> None:
    first = _event(correlation_id="corr-1", source_module="ventes")
    second = _event("payment.received")
    store.append(first)
    store.append(second)
    assert store.list_events() == [first, second]


def test_filter_by_type(store: SqlEventStore) -> None:
    store.append(_event("a"))
    store.append(_event("b"))
    store.append(_event("a"))
    assert [e.type for e in store.list_events("a")] == ["a", "a"]
    assert store.list_events("inconnu") == []


def test_republishing_the_same_event_id_stores_it_once(store: SqlEventStore) -> None:
    event = _event()
    store.append(event)
    store.append(event)
    assert len(store.list_events()) == 1


def test_non_json_payload_values_are_read_back_as_text(store: SqlEventStore) -> None:
    from decimal import Decimal

    store.append(Event(type="x", payload={"montant": Decimal("12.50")}))
    assert store.list_events()[0].payload == {"montant": "12.50"}


def test_events_survive_a_restart_and_can_be_replayed(engine: Engine, store: SqlEventStore) -> None:
    bus = EventBus(store)
    bus.publish(_event())
    bus.publish(_event("payment.received"))

    seen: list[str] = []
    restarted = EventBus(SqlEventStore(engine))  # nouveau bus, même base
    restarted.subscribe("*", lambda e: seen.append(e.type))
    assert restarted.replay() == 2
    assert seen == ["invoice.issued", "payment.received"]


def test_handler_failure_event_is_persisted(store: SqlEventStore) -> None:
    bus = EventBus(store)

    def broken(_event: Event) -> None:
        raise RuntimeError("boom")

    bus.subscribe("invoice.issued", broken)
    bus.publish(_event())
    assert [e.type for e in store.list_events()] == ["invoice.issued", EVENT_HANDLER_FAILED]
