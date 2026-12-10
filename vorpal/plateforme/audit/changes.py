"""Journal des changements par entreprise (brique D7, cahier §5.5) : écriture, compactage, lecture.

Ce module vit dans la Plateforme et n'importe AUCUN module métier (R1). Il observe les tables métier
de la base de l'entreprise par des triggers SQL posés par ``install_change_tracking`` ; les tables
suivies sont décrites dans ``data/change_entities.json`` (seule source : type d'entité, module, table,
permission de lecture, chemin de lecture D5).

Garanties
---------
- **Atomicité** : l'entrée du journal est écrite DANS la transaction de l'écriture métier. Un rollback
  annule les deux ; si l'écriture du journal échoue, l'écriture métier échoue aussi (aucune
  divergence silencieuse possible).
- **Ordre** : ``seq`` est alloué en incrémentant la ligne unique de ``plateforme_changes_tete`` (compteur
  transactionnel, jamais une séquence PostgreSQL : pas de trou après un rollback).
  PostgreSQL : le trigger est un trigger de CONTRAINTE DIFFÉRÉ (``DEFERRABLE INITIALLY DEFERRED``) : il
  s'exécute au COMMIT, prend le verrou de la ligne de tête en dernier et le garde jusqu'à la fin du
  commit. L'ordre de ``seq`` est donc l'ordre de validation, un lecteur qui voit ``seq`` N voit tout
  ce qui est inférieur, et aucun verrou de ligne métier n'est repris (pas d'interblocage avec les
  écritures métier). SQLite : un seul écrivain à la fois, le trigger s'exécute dans la transaction.
- **Pointeurs** : une entrée dit « cette entité a changé » (type, id, opération, version,
  horodatages), pas ce qu'elle contient ; le client relit l'entité par les routes de lecture D5.
- **Ajout seul** : ``UPDATE`` et ``DELETE`` sur le journal sont refusés par la base, sauf pendant le
  compactage (``compact_changes``), qui seul peut retirer des entrées.

Différences entre moteurs (documentées, voir docs/api/D7_FLUX_CHANGEMENTS.md) : PostgreSQL ne garde
qu'une entrée par entité et par transaction (l'état final) ; SQLite peut en garder plusieurs (les
états intermédiaires d'une même sauvegarde). Le contrat reste identique : la dernière entrée d'une
entité porte son état final.

Sécurité SQL : les identifiants (tables, déclencheurs) viennent du JSON, sont validés par expression
régulière à la lecture PUIS cités par le préparateur d'identifiants du moteur ; aucune valeur
dynamique n'est concaténée dans une requête (valeurs passées en paramètres liés).
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    Index,
    Integer,
    String,
    bindparam,
    insert,
    inspect,
    select,
    text,
    update,
)
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from vorpal.core.errors import VorpalError

DEFAULT_ENTITIES_PATH = Path(__file__).parent.parent / "data" / "change_entities.json"
#: Colonnes que doit porter toute table suivie (D3 : synchronisation).
REQUIRED_COLUMNS = frozenset({"id", "version", "updated_at", "deleted_at"})
OP_UPSERT = "upsert"
OP_DELETE = "delete"

_ENTITY_TYPE = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
_TABLE = re.compile(r"^[a-z][a-z0-9_]{0,62}$")
_PERMISSION = re.compile(r"^[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*$")
_LOCK_KEY = 7_007_000_001  # verrou consultatif PostgreSQL : un seul installateur / compacteur à la fois

BigId = BigInteger().with_variant(Integer(), "sqlite")


class ChangesError(VorpalError):
    """Le flux de changements ne peut pas être servi ou installé (``code`` stable)."""


class ChangesBase(DeclarativeBase):
    """Tables du journal des changements (distinctes de ``TenantBase`` : la version 1 est inchangée)."""


class ChangeRow(ChangesBase):
    __tablename__ = "plateforme_changes"
    __table_args__ = (
        Index("ix_plateforme_changes_entity", "entity_type", "entity_id", "seq"),
        CheckConstraint("op IN ('upsert', 'delete')", name="ck_plateforme_changes_op"),
    )

    seq: Mapped[int] = mapped_column(BigId, primary_key=True, autoincrement=False)
    entity_type: Mapped[str] = mapped_column(String(32), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(200), nullable=False)
    op: Mapped[str] = mapped_column(String(8), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    txid: Mapped[int | None] = mapped_column(BigInteger, nullable=True)  # PostgreSQL : dédoublonnage par transaction


class ChangeHead(ChangesBase):
    """Ligne unique : compteur ``seq`` (verrou d'allocation), ``horizon`` et nombre de ``purges`` de compactage."""

    __tablename__ = "plateforme_changes_tete"
    __table_args__ = (CheckConstraint("id = 1", name="ck_plateforme_changes_tete_unique"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    seq: Mapped[int] = mapped_column(BigId, nullable=False)
    horizon: Mapped[int] = mapped_column(BigId, nullable=False, default=0)
    purges: Mapped[int] = mapped_column(BigId, nullable=False, default=0)  # nombre de purges de marqueurs


class ChangeCompaction(ChangesBase):
    """Drapeau transactionnel : une ligne n'existe que pendant la transaction de compactage."""

    __tablename__ = "plateforme_changes_compactage"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)


class ChangeTracked(ChangesBase):
    """Entités dont le suivi est installé (triggers posés ET lignes antérieures amorcées)."""

    __tablename__ = "plateforme_changes_suivi"

    entity_type: Mapped[str] = mapped_column(String(32), primary_key=True)
    table_name: Mapped[str] = mapped_column(String(63), nullable=False)
    installe_le: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


# -- registre des entités suivies ----------------------------------------------------------------------
@dataclass(frozen=True)
class TrackedEntity:
    entity_type: str
    module: str
    table: str
    permission: str
    read_path: str  # chemin D5 relatif à /api/v1, avec « {id} »

    def href(self, entity_id: str) -> str:
        return "/api/v1" + self.read_path.replace("{id}", entity_id)


def parse_entities(raw: object) -> tuple[TrackedEntity, ...]:
    """Valide le contenu de ``change_entities.json`` ; toute anomalie est refusée (jamais ignorée)."""
    if not isinstance(raw, dict) or raw.get("version") != 1:
        raise ChangesError("change_entities.json : objet de version 1 attendu.", code="changes_registry_invalid")
    items = raw.get("entities")
    if not isinstance(items, list) or not items:
        raise ChangesError("change_entities.json : liste « entities » non vide attendue.", code="changes_registry_invalid")
    found: list[TrackedEntity] = []
    for index, item in enumerate(items):
        where = f"change_entities.json, entité n°{index + 1}"
        if not isinstance(item, dict) or set(item) != {"entity_type", "module", "table", "permission", "read_path"}:
            raise ChangesError(f"{where} : clés attendues entity_type, module, table, permission, read_path.", code="changes_registry_invalid")
        values = {key: item[key] for key in item}
        if not all(isinstance(v, str) for v in values.values()):
            raise ChangesError(f"{where} : valeurs textuelles attendues.", code="changes_registry_invalid")
        entity = TrackedEntity(**values)
        if not _ENTITY_TYPE.fullmatch(entity.entity_type):
            raise ChangesError(f"{where} : entity_type invalide.", code="changes_registry_invalid")
        if not _TABLE.fullmatch(entity.table) or not _ENTITY_TYPE.fullmatch(entity.module):
            raise ChangesError(f"{where} : table ou module invalide.", code="changes_registry_invalid")
        if not _PERMISSION.fullmatch(entity.permission):
            raise ChangesError(f"{where} : permission invalide.", code="changes_registry_invalid")
        if not entity.read_path.startswith("/") or entity.read_path.count("{id}") != 1:
            raise ChangesError(f"{where} : read_path doit commencer par « / » et contenir « {{id}} » une fois.", code="changes_registry_invalid")
        found.append(entity)
    if len({e.entity_type for e in found}) != len(found) or len({e.table for e in found}) != len(found):
        raise ChangesError("change_entities.json : entity_type et table doivent être uniques.", code="changes_registry_invalid")
    return tuple(found)


def load_entities(path: Path | None = None) -> tuple[TrackedEntity, ...]:
    target = path or DEFAULT_ENTITIES_PATH
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ChangesError(f"change_entities.json illisible : {exc}", code="changes_registry_invalid") from exc
    return parse_entities(raw)


# -- version 2 du schéma Plateforme (journal, tête, garde, fonction de capture) ----------------------------
_PG_GUARD_FUNCTION = """
CREATE OR REPLACE FUNCTION plateforme_changes_garde() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'DELETE' AND EXISTS (SELECT 1 FROM plateforme_changes_compactage) THEN
        RETURN OLD;
    END IF;
    RAISE EXCEPTION 'journal des changements en ajout seul';
END;
$$ LANGUAGE plpgsql
"""
_PG_GUARD_TRIGGER = (
    "CREATE TRIGGER plateforme_changes_ajout_seul BEFORE UPDATE OR DELETE ON plateforme_changes "
    "FOR EACH ROW EXECUTE FUNCTION plateforme_changes_garde()"
)
# Fonction de capture PostgreSQL : exécutée AU COMMIT (trigger de contrainte différé). Elle relit l'état
# FINAL de la ligne (lecture simple, aucun verrou de ligne métier), n'émet qu'une entrée par entité et par
# transaction, puis alloue ``seq`` en verrouillant la ligne de tête (dernier verrou de la transaction).
_PG_CAPTURE_FUNCTION = """
CREATE OR REPLACE FUNCTION plateforme_changes_capture() RETURNS trigger AS $$
DECLARE
    v_type text := TG_ARGV[0];
    v_id text;
    v_ver integer;
    v_upd timestamptz;
    v_del timestamptz;
    v_seq bigint;
    v_tx bigint := CAST(CAST(pg_current_xact_id() AS text) AS bigint);
BEGIN
    IF TG_OP = 'DELETE' THEN
        v_id := OLD.id;
    ELSE
        v_id := NEW.id;
    END IF;
    EXECUTE format('SELECT version, updated_at, deleted_at FROM %I.%I WHERE id = $1',
                   TG_TABLE_SCHEMA, TG_TABLE_NAME)
        INTO v_ver, v_upd, v_del USING v_id;
    IF v_ver IS NULL THEN
        IF TG_OP = 'INSERT' THEN
            RETURN NULL;  -- ligne créée puis supprimée dans la même transaction : jamais visible
        END IF;
        v_ver := OLD.version;
        v_upd := OLD.updated_at;
        v_del := now();  -- suppression physique : marqueur de suppression
    ELSIF TG_OP <> 'DELETE' AND NEW.version <> v_ver THEN
        RETURN NULL;  -- état intermédiaire : l'événement de l'état final émettra l'entrée
    END IF;
    IF EXISTS (SELECT 1 FROM plateforme_changes
               WHERE entity_type = v_type AND entity_id = v_id AND txid = v_tx) THEN
        RETURN NULL;  -- déjà émise par cette transaction
    END IF;
    UPDATE plateforme_changes_tete SET seq = seq + 1 WHERE id = 1 RETURNING seq INTO v_seq;
    INSERT INTO plateforme_changes (seq, entity_type, entity_id, op, version, updated_at, deleted_at, txid)
    VALUES (v_seq, v_type, v_id, CASE WHEN v_del IS NULL THEN 'upsert' ELSE 'delete' END,
            v_ver, v_upd, v_del, v_tx);
    RETURN NULL;
END;
$$ LANGUAGE plpgsql
"""
_SQLITE_GUARD_TRIGGERS = (
    (
        "CREATE TRIGGER IF NOT EXISTS plateforme_changes_pas_update BEFORE UPDATE ON plateforme_changes "
        "BEGIN SELECT RAISE(ABORT, 'journal des changements en ajout seul'); END"
    ),
    (
        "CREATE TRIGGER IF NOT EXISTS plateforme_changes_pas_delete BEFORE DELETE ON plateforme_changes "
        "WHEN NOT EXISTS (SELECT 1 FROM plateforme_changes_compactage) "
        "BEGIN SELECT RAISE(ABORT, 'journal des changements en ajout seul'); END"
    ),
)


def changes_step_2(engine: Engine) -> None:
    """Version 2 du module ``plateforme`` : journal des changements. Additive et idempotente.

    Ne dépend d'aucune table métier : la pose des triggers sur les tables suivies est faite par
    ``install_change_tracking`` (provisionnement, ou ``scripts/d7_migrate_tenants.py``).
    """
    dialect = engine.dialect.name
    if dialect not in ("postgresql", "sqlite"):
        raise NotImplementedError(f"Moteur SQL non pris en charge : {dialect}")
    with _exclusive(engine) as conn:
        ChangesBase.metadata.create_all(conn)
        values = {"id": 1, "seq": 0, "horizon": 0, "purges": 0}
        if dialect == "postgresql":
            conn.execute(pg_insert(ChangeHead).values(**values).on_conflict_do_nothing())
            conn.execute(text(_PG_GUARD_FUNCTION))
            conn.execute(text("DROP TRIGGER IF EXISTS plateforme_changes_ajout_seul ON plateforme_changes"))
            conn.execute(text(_PG_GUARD_TRIGGER))
            conn.execute(text(_PG_CAPTURE_FUNCTION))
        else:
            conn.execute(sqlite_insert(ChangeHead).values(**values).on_conflict_do_nothing())
            for statement in _SQLITE_GUARD_TRIGGERS:
                conn.execute(text(statement))


# -- transaction d'écriture exclusive ---------------------------------------------------------------------
@contextmanager
def _exclusive(engine: Engine) -> Iterator[Connection]:
    """Transaction d'installation ou de compactage, sérialisée entre exécutions concurrentes.

    PostgreSQL : verrou consultatif de transaction (relâché au commit ou au rollback). SQLite :
    ``BEGIN IMMEDIATE`` (un seul écrivain) ; tout (DDL compris) est annulé en cas d'échec.
    """
    with engine.connect() as conn:
        if engine.dialect.name == "sqlite":
            conn.exec_driver_sql("BEGIN IMMEDIATE")
        else:
            conn.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": _LOCK_KEY})
        try:
            yield conn
            conn.commit()
        except BaseException:
            conn.rollback()
            raise


# -- pose du suivi sur les tables métier ----------------------------------------------------------------------
@dataclass(frozen=True)
class TrackingResult:
    entity_type: str
    status: str  # installed | already | skipped
    detail: str = ""
    backfilled: int = 0


def _literal(value: str) -> str:
    """Littéral SQL d'une valeur déjà validée (type d'entité) : refuse tout caractère hors liste blanche."""
    if not _ENTITY_TYPE.fullmatch(value):
        raise ChangesError("Type d'entité invalide.", code="changes_registry_invalid")
    return f"'{value}'"


def _trigger_name(entity: TrackedEntity, suffix: str = "") -> str:
    return f"plateforme_chg_{entity.entity_type}{suffix}"


def _create_capture_triggers(conn: Connection, entity: TrackedEntity) -> None:
    quote = conn.dialect.identifier_preparer.quote
    table = quote(entity.table)
    if conn.dialect.name == "postgresql":
        name = quote(_trigger_name(entity))
        conn.execute(text(f"DROP TRIGGER IF EXISTS {name} ON {table}"))
        conn.execute(
            text(
                f"CREATE CONSTRAINT TRIGGER {name} AFTER INSERT OR UPDATE OR DELETE ON {table} "
                "DEFERRABLE INITIALLY DEFERRED FOR EACH ROW "
                f"EXECUTE FUNCTION plateforme_changes_capture({_literal(entity.entity_type)})"
            )
        )
        return
    kind = _literal(entity.entity_type)
    allocate = (
        # SQLite attribue seul un identifiant à une clé NULL : sans ligne de tête, on refuse explicitement.
        "SELECT RAISE(ABORT, 'tete du journal des changements absente') "
        "WHERE NOT EXISTS (SELECT 1 FROM plateforme_changes_tete WHERE id = 1); "
        "UPDATE plateforme_changes_tete SET seq = seq + 1 WHERE id = 1; "
        "INSERT INTO plateforme_changes (seq, entity_type, entity_id, op, version, updated_at, deleted_at) "
        f"VALUES ((SELECT seq FROM plateforme_changes_tete WHERE id = 1), {kind}, "
    )
    upsert_values = (
        "NEW.id, CASE WHEN NEW.deleted_at IS NULL THEN 'upsert' ELSE 'delete' END, "
        "NEW.version, NEW.updated_at, NEW.deleted_at); "
    )
    delete_values = (
        "OLD.id, 'delete', OLD.version, OLD.updated_at, strftime('%Y-%m-%d %H:%M:%f', 'now')); "
    )
    for verb, suffix, values in (
        ("INSERT", "_ins", upsert_values),
        ("UPDATE", "_upd", upsert_values),
        ("DELETE", "_del", delete_values),
    ):
        name = quote(_trigger_name(entity, suffix))
        conn.execute(text(f"DROP TRIGGER IF EXISTS {name}"))
        conn.execute(
            text(f"CREATE TRIGGER {name} AFTER {verb} ON {table} BEGIN {allocate}{values} END")
        )


def _backfill(conn: Connection, entity: TrackedEntity) -> int:
    """Une entrée par ligne existante (état courant), sous le verrou de tête, dans la transaction d'installation."""
    table = conn.dialect.identifier_preparer.quote(entity.table)
    count = int(conn.execute(text(f"SELECT count(*) FROM {table}")).scalar_one())
    if count == 0:
        return 0
    conn.execute(
        text("UPDATE plateforme_changes_tete SET seq = seq + :n WHERE id = 1"), {"n": count}
    )
    end = int(conn.execute(text("SELECT seq FROM plateforme_changes_tete WHERE id = 1")).scalar_one())
    conn.execute(
        text(
            "INSERT INTO plateforme_changes "
            "(seq, entity_type, entity_id, op, version, updated_at, deleted_at, txid) "
            "SELECT CAST(:start AS BIGINT) + row_number() OVER (ORDER BY updated_at, id), "
            "CAST(:kind AS VARCHAR), id, "
            "CASE WHEN deleted_at IS NULL THEN 'upsert' ELSE 'delete' END, "
            f"version, updated_at, deleted_at, NULL FROM {table}"
        ),
        {"start": end - count, "kind": entity.entity_type},
    )
    return count


def _install_one(engine: Engine, entity: TrackedEntity, now: datetime) -> TrackingResult:
    with _exclusive(engine) as conn:
        inspector = inspect(conn)
        if not inspector.has_table(entity.table):
            return TrackingResult(entity.entity_type, "skipped", f"table « {entity.table} » absente")
        columns = {str(c["name"]) for c in inspector.get_columns(entity.table)}
        missing = sorted(REQUIRED_COLUMNS - columns)
        if missing:
            raise ChangesError(
                f"Table « {entity.table} » : colonnes de synchronisation manquantes {missing}.",
                code="changes_tracking_invalid",
            )
        quoted = conn.dialect.identifier_preparer.quote(entity.table)
        if conn.dialect.name == "postgresql":  # plus aucune écriture concurrente jusqu'au commit
            conn.execute(text(f"LOCK TABLE {quoted} IN SHARE ROW EXCLUSIVE MODE"))
        _create_capture_triggers(conn, entity)  # (re)posés à chaque exécution : idempotent
        known = conn.execute(
            select(ChangeTracked.entity_type).where(ChangeTracked.entity_type == entity.entity_type)
        ).first()
        if known is not None:
            return TrackingResult(entity.entity_type, "already")
        rows = _backfill(conn, entity)
        conn.execute(
            insert(ChangeTracked).values(
                entity_type=entity.entity_type, table_name=entity.table, installe_le=now
            )
        )
        return TrackingResult(entity.entity_type, "installed", backfilled=rows)


def install_change_tracking(
    engine: Engine,
    entities: Sequence[TrackedEntity] | None = None,
    *,
    now: datetime | None = None,
) -> list[TrackingResult]:
    """Pose les triggers de capture sur les tables suivies et amorce les lignes antérieures.

    IDEMPOTENT et sans fenêtre de perte : pour chaque entité, une seule transaction verrouille la
    table (PostgreSQL), (re)crée les triggers, amorce UNE entrée par ligne existante (une seule fois :
    ``plateforme_changes_suivi``) puis enregistre le suivi. Un échec annule toute la transaction de
    l'entité ; relancer reprend là où cela s'est arrêté. Les tables absentes (module non installé pour
    cette entreprise) sont ignorées et seront prises au prochain passage.
    """
    stamp = now or datetime.now(UTC)
    return [_install_one(engine, entity, stamp) for entity in (entities or load_entities())]


def tracked_types(engine: Engine) -> frozenset[str]:
    """Types d'entités dont le suivi est installé (vide si le schéma D7 est absent)."""
    with engine.connect() as conn:
        return frozenset(str(r[0]) for r in conn.execute(select(ChangeTracked.entity_type)))


# -- compactage --------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class CompactionReport:
    superseded_removed: int
    entities_purged: int
    tombstone_entries_removed: int
    horizon: int
    purges: int  # génération : augmente à chaque compactage qui purge au moins un marqueur
    head: int
    remaining: int


def compact_changes(
    engine: Engine, *, retention: timedelta, now: datetime | None = None
) -> CompactionReport:
    """Compacte le journal : seule opération autorisée à retirer des entrées (une transaction).

    1. Les marqueurs de suppression plus vieux que ``retention`` sont purgés avec TOUTES les entrées
       de leur entité ; l'horizon monte au plus grand ``seq`` purgé : un curseur plus ancien ne peut
       plus garantir de voir cette suppression, il est refusé (410 ``cursor_expired``).
    2. Les entrées remplacées par une plus récente de la même entité sont retirées SANS toucher à
       l'horizon : la dernière entrée de chaque entité reste, un client en retard la reçoit.
    Le drapeau ``plateforme_changes_compactage`` n'existe qu'à l'intérieur de la transaction : la garde
    de la base laisse passer ces suppressions-là, et elles seulement.
    """
    if retention < timedelta(0):
        raise ChangesError("La durée de rétention ne peut pas être négative.", code="invalid_retention")
    cutoff = (now or datetime.now(UTC)) - retention
    stamp = bindparam("cutoff", cutoff, type_=DateTime(timezone=True))
    latest_old_tombstone = (
        "FROM plateforme_changes d WHERE d.op = 'delete' AND d.deleted_at < :cutoff AND NOT EXISTS "
        "(SELECT 1 FROM plateforme_changes n WHERE n.entity_type = d.entity_type "
        "AND n.entity_id = d.entity_id AND n.seq > d.seq)"
    )
    with _exclusive(engine) as conn:
        conn.execute(update(ChangeHead).where(ChangeHead.id == 1).values(seq=ChangeHead.seq))  # verrou de tête
        conn.execute(insert(ChangeCompaction).values(id=1))
        row = conn.execute(
            text(f"SELECT max(d.seq), count(*) {latest_old_tombstone}").bindparams(stamp)
        ).one()
        top, purged = (int(row[0]) if row[0] is not None else 0), int(row[1])
        tomb_removed = 0
        if purged:
            tomb_removed = int(
                conn.execute(
                    text(
                        "DELETE FROM plateforme_changes WHERE EXISTS (SELECT 1 FROM plateforme_changes d "
                        "WHERE d.entity_type = plateforme_changes.entity_type "
                        "AND d.entity_id = plateforme_changes.entity_id AND d.op = 'delete' "
                        "AND d.deleted_at < :cutoff AND NOT EXISTS (SELECT 1 FROM plateforme_changes n "
                        "WHERE n.entity_type = d.entity_type AND n.entity_id = d.entity_id AND n.seq > d.seq))"
                    ).bindparams(stamp)
                ).rowcount
            )
        superseded = int(
            conn.execute(
                text(
                    "DELETE FROM plateforme_changes WHERE EXISTS (SELECT 1 FROM plateforme_changes n "
                    "WHERE n.entity_type = plateforme_changes.entity_type "
                    "AND n.entity_id = plateforme_changes.entity_id AND n.seq > plateforme_changes.seq)"
                )
            ).rowcount
        )
        if purged:
            conn.execute(
                text(
                    "UPDATE plateforme_changes_tete SET purges = purges + 1, "
                    "horizon = CASE WHEN horizon < :h THEN CAST(:h AS BIGINT) ELSE horizon END WHERE id = 1"
                ),
                {"h": top},
            )
        conn.execute(text("DELETE FROM plateforme_changes_compactage"))
        head_row = conn.execute(
            select(ChangeHead.seq, ChangeHead.horizon, ChangeHead.purges).where(ChangeHead.id == 1)
        ).one()
        remaining = int(conn.execute(text("SELECT count(*) FROM plateforme_changes")).scalar_one())
    return CompactionReport(
        superseded_removed=superseded,
        entities_purged=purged,
        tombstone_entries_removed=tomb_removed,
        horizon=int(head_row.horizon),
        purges=int(head_row.purges),
        head=int(head_row.seq),
        remaining=remaining,
    )


# -- lecture ---------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class ChangeEntry:
    seq: int
    entity_type: str
    entity_id: str
    op: str
    version: int
    updated_at: datetime
    deleted_at: datetime | None


@dataclass(frozen=True)
class ChangePage:
    entries: tuple[ChangeEntry, ...]
    has_more: bool
    next_seq: int  # curseur à rendre pour la suite (dernière entrée servie, ou la tête si le client est à jour)
    head: int
    horizon: int
    generation: int  # purges comptées AVANT la lecture des entrées : à mettre dans le curseur rendu
    generation_end: int  # purges comptées APRÈS la lecture : sert à juger le curseur reçu


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None:  # SQLite restitue des datetimes naïfs (toujours UTC ici)
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def read_changes(
    engine: Engine, *, after: int, types: Sequence[str], limit: int
) -> ChangePage:
    """Page de changements STRICTEMENT après ``after``, dans l'ordre de ``seq``, limitée aux ``types``.

    Ordre des lectures (voir la preuve dans ADR-021) : tête, puis entrées bornées par cette tête, puis
    horizon. Toute entrée de ``seq`` ≤ tête lue est déjà validée (ordre de validation = ordre de
    ``seq``) ; l'horizon relu EN DERNIER ne peut que monter : une page n'est jamais jugée valide à
    tort. Quand tout ce qui est visible est servi, le curseur avance jusqu'à la tête (les entrées d'un
    type masqué ne sont pas relues à chaque appel).
    """
    if limit < 1:
        raise ValueError("limit doit être positif.")
    with engine.connect() as conn:
        head_row = conn.execute(
            select(ChangeHead.seq, ChangeHead.purges).where(ChangeHead.id == 1)
        ).one_or_none()
        if head_row is None:
            raise ChangesError("Journal des changements non initialisé.", code="changes_not_ready")
        head, generation = int(head_row[0]), int(head_row[1])
        rows: list[Any] = []
        if types and after < head:
            stmt = (
                select(ChangeRow)
                .where(ChangeRow.seq > after, ChangeRow.seq <= head, ChangeRow.entity_type.in_(list(types)))
                .order_by(ChangeRow.seq)
                .limit(limit + 1)
            )
            rows = list(conn.execute(stmt).all())
        end = conn.execute(
            select(ChangeHead.horizon, ChangeHead.purges).where(ChangeHead.id == 1)
        ).one()
        horizon, generation_end = int(end[0]), int(end[1])
    has_more = len(rows) > limit
    page = rows[:limit]
    entries = tuple(
        ChangeEntry(
            seq=r.seq,
            entity_type=r.entity_type,
            entity_id=r.entity_id,
            op=r.op,
            version=r.version,
            updated_at=_utc(r.updated_at),
            deleted_at=_utc(r.deleted_at) if r.deleted_at is not None else None,
        )
        for r in page
    )
    next_seq = entries[-1].seq if has_more else head
    return ChangePage(
        entries=entries,
        has_more=has_more,
        next_seq=next_seq,
        head=head,
        horizon=horizon,
        generation=generation,
        generation_end=generation_end,
    )


def stale_reason(*, after: int, generation: int, page: ChangePage) -> str | None:
    """Pourquoi un curseur (position ``after``, émis à la génération ``generation``) ne peut plus servir.

    ``None`` : il est valable. ``"ahead"`` : il dépasse le journal (base restaurée). ``"horizon"`` : une purge de
    marqueurs a eu lieu depuis son émission ET il est antérieur à l'horizon (le client a pu manquer une
    suppression). Une synchronisation complète démarrée APRÈS la purge garde donc un curseur valable de page
    en page, même inférieur à l'horizon : les entités vivantes conservent d'anciens ``seq``.
    """
    if after > page.head or generation > page.generation_end:
        return "ahead"
    if generation != page.generation_end and after < page.horizon:
        return "horizon"
    return None


def pending_tracking(engine: Engine, entities: Sequence[TrackedEntity] | None = None) -> list[str]:
    """Types dont la table existe mais dont le suivi n'est pas (encore) installé (lecture seule)."""
    with engine.connect() as conn:
        inspector = inspect(conn)
        try:
            done = {str(r[0]) for r in conn.execute(select(ChangeTracked.entity_type))}
        except Exception:  # schéma D7 absent : tout reste à faire
            done = set()
        return [
            e.entity_type
            for e in (entities or load_entities())
            if inspector.has_table(e.table) and e.entity_type not in done
        ]
