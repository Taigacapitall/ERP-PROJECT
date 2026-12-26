"""Projecteur factice (F1) sur une table métier factice suivie par le journal D7."""

from __future__ import annotations

import os
from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import text
from sqlalchemy.engine import Connection, Engine

from vorpal.plateforme.audit.changes import TrackedEntity, install_change_tracking
from vorpal.plateforme.audit.schema import apply_schema
from vorpal.plateforme.dashboard.contract import Contribution, EntityKey, Snapshot

TRACKED = (
    TrackedEntity("f1doc", "f1", "f1_docs", "f1.view", "/f1/{id}"),
    TrackedEntity("f1pay", "f1", "f1_pays", "f1.view", "/p/{id}"),
)


def make_tenant(engine: Engine) -> None:
    apply_schema(engine)
    with engine.begin() as conn:
        common = "id VARCHAR(40) PRIMARY KEY, version INTEGER, updated_at TIMESTAMP, deleted_at TIMESTAMP"
        conn.execute(text(f"CREATE TABLE f1_docs ({common}, jour VARCHAR(10), devise VARCHAR(3), montant VARCHAR(30))"))
        conn.execute(text(f"CREATE TABLE f1_pays ({common}, doc_id VARCHAR(40), montant VARCHAR(30))"))
    install_change_tracking(engine, TRACKED)


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def save_doc(engine: Engine, doc: str, amount: str, currency: str = "USD", day: str = "2026-12-01") -> None:
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO f1_docs VALUES (:i, 1, :n, NULL, :j, :d, :m) ON CONFLICT (id) DO UPDATE SET "
                "version = f1_docs.version + 1, updated_at = :n, jour = :j, devise = :d, montant = :m"
            ),
            {"i": doc, "n": _now(), "j": day, "d": currency, "m": amount},
        )


def save_pay(engine: Engine, pay: str, doc: str, amount: str) -> None:
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO f1_pays VALUES (:i, 1, :n, NULL, :d, :m) ON CONFLICT (id) DO UPDATE SET "
                "version = f1_pays.version + 1, updated_at = :n, doc_id = :d, montant = :m"
            ),
            {"i": pay, "n": _now(), "d": doc, "m": amount},
        )


def delete_doc(engine: Engine, doc: str) -> None:
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM f1_docs WHERE id = :i"), {"i": doc})


class FakeProjector:
    """Ventes et créance ouverte par échéance. ``kill_after`` : meurt brutalement au n-ième calcul."""

    name = "factice"
    entity_types = frozenset({"f1doc", "f1pay"})

    def __init__(self, version: int = 1, kill_after: int | None = None) -> None:
        self.version = version
        self.kill_after = kill_after
        self.calls = 0

    def compute(self, conn: Connection, key: EntityKey) -> Snapshot:
        self.calls += 1
        if self.kill_after is not None and self.calls >= self.kill_after:
            os._exit(9)
        if key.entity_type == "f1pay":
            row = conn.execute(text("SELECT doc_id FROM f1_pays WHERE id = :i"), {"i": key.entity_id}).one_or_none()
            return Snapshot() if row is None else Snapshot(links=(EntityKey("f1doc", row.doc_id),))
        doc = conn.execute(text("SELECT * FROM f1_docs WHERE id = :i"), {"i": key.entity_id}).one_or_none()
        if doc is None:
            return Snapshot()
        paid = sum(
            (Decimal(r.montant) for r in conn.execute(text("SELECT montant FROM f1_pays WHERE doc_id = :i"), {"i": key.entity_id})),
            Decimal(0),
        )
        day, amount = date.fromisoformat(doc.jour), Decimal(doc.montant)
        found = [Contribution("sales", day, doc.devise, amount)]
        if amount != paid:
            found.append(Contribution("receivable.open", day, doc.devise, amount - paid))
        return Snapshot(tuple(found))
