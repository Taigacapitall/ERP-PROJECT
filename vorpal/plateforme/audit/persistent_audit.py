"""Journal d'audit persistant (brique G1) : même chaîne SHA-256 que le Core, stockage SQL en ajout seul.

``PersistentAuditLog`` hérite de ``AuditLog`` (Core inchangé) et lui substitue le stockage. Chaque
écriture est une transaction courte et autonome : la tête de chaîne est verrouillée pendant l'écriture,
ce qui sérialise les écrivains concurrents sans trou ni doublon de numéro.

Les champs ``before``/``after`` sont stockés en JSON canonique : les valeurs non JSON (Decimal,
datetime...) sont relues sous forme de texte, exactement comme le Core les hache (``default=str``).
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import insert, select, update
from sqlalchemy.engine import Engine
from sqlalchemy.exc import NoResultFound, OperationalError, ProgrammingError

from vorpal.core.audit import GENESIS_HASH, AuditEntry, AuditLog, compute_entry_hash
from vorpal.plateforme.audit.schema import AuditHead, AuditRow

_BATCH = 500


class AuditError(Exception):
    """Journal d'audit inutilisable (par exemple schéma non appliqué)."""


def _dump(data: object) -> str | None:
    return None if data is None else json.dumps(data, sort_keys=True, ensure_ascii=False, default=str)


def _load(text: str | None) -> dict[str, object] | None:
    return None if text is None else json.loads(text)


def _to_entry(row: Any) -> AuditEntry:
    return AuditEntry(
        seq=row.seq, timestamp=datetime.fromisoformat(row.horodatage), user=row.utilisateur,
        action=row.action, entity=row.entite, entity_id=row.entite_id, before=_load(row.avant),
        after=_load(row.apres), prev_hash=row.prev_hash, entry_hash=row.entry_hash,
    )


class PersistentAuditLog(AuditLog):
    def __init__(self, engine: Engine) -> None:
        super().__init__()
        self._engine = engine

    @property
    def entries(self) -> tuple[AuditEntry, ...]:
        return tuple(self.iter_entries())

    def iter_entries(self, *, after_seq: int = 0, up_to_seq: int | None = None) -> Iterator[AuditEntry]:
        """Entrées par ordre de numéro, lues par paquets (pas de chargement complet en mémoire)."""
        last = after_seq
        while True:
            stmt = select(AuditRow).where(AuditRow.seq > last).order_by(AuditRow.seq).limit(_BATCH)
            if up_to_seq is not None:
                stmt = stmt.where(AuditRow.seq <= up_to_seq)
            with self._engine.connect() as conn:
                rows = conn.execute(stmt).all()
            if not rows:
                return
            for row in rows:
                yield _to_entry(row)
            last = rows[-1].seq

    def count(self) -> int:
        with self._engine.connect() as conn:
            return int(conn.execute(select(AuditHead.seq)).scalar_one())

    def record(
        self,
        user: str,
        action: str,
        entity: str,
        entity_id: str,
        before: dict[str, object] | None = None,
        after: dict[str, object] | None = None,
        timestamp: datetime | None = None,
    ) -> AuditEntry:
        ts = timestamp or datetime.now(UTC)
        before_text, after_text = _dump(before), _dump(after)
        # On hache les valeurs relues depuis le JSON : l'entrée renvoyée est identique à toute lecture ultérieure.
        before_n, after_n = _load(before_text), _load(after_text)
        with self._engine.begin() as conn:
            try:
                head = conn.execute(
                    update(AuditHead).where(AuditHead.id == 1)
                    .values(seq=AuditHead.seq + 1)
                    .returning(AuditHead.seq, AuditHead.dernier_hash)
                ).one()
            except (NoResultFound, ProgrammingError, OperationalError) as exc:
                if isinstance(exc, OperationalError) and "no such table" not in str(exc):
                    raise  # vraie panne de connexion : ne pas la masquer
                raise AuditError("Schéma d'audit absent : appliquer apply_schema() à la base.") from exc
            seq, prev_hash = int(head.seq), str(head.dernier_hash)
            entry_hash = compute_entry_hash(
                seq=seq, timestamp=ts, user=user, action=action, entity=entity,
                entity_id=entity_id, before=before_n, after=after_n, prev_hash=prev_hash,
            )
            conn.execute(
                insert(AuditRow).values(
                    seq=seq, horodatage=ts.isoformat(), utilisateur=user, action=action,
                    entite=entity, entite_id=entity_id, avant=before_text, apres=after_text,
                    prev_hash=prev_hash, entry_hash=entry_hash,
                )
            )
            conn.execute(update(AuditHead).where(AuditHead.id == 1).values(dernier_hash=entry_hash))
        return AuditEntry(
            seq=seq, timestamp=ts, user=user, action=action, entity=entity, entity_id=entity_id,
            before=before_n, after=after_n, prev_hash=prev_hash, entry_hash=entry_hash,
        )

    def verify_chain(self) -> bool:
        """Revérifie toute la chaîne depuis la base : liens, hachages, numérotation et tête de chaîne.

        Détecte une ligne modifiée, supprimée ou une troncature de fin. Pendant des écritures
        concurrentes, vérifie le préfixe connu au début de l'appel.
        """
        try:
            with self._engine.connect() as conn:
                head = conn.execute(select(AuditHead.seq, AuditHead.dernier_hash)).one()
            expected_prev, expected_seq = GENESIS_HASH, 0
            for entry in self.iter_entries(up_to_seq=int(head.seq)):
                expected_seq += 1
                if entry.seq != expected_seq or entry.prev_hash != expected_prev:
                    return False
                recomputed = compute_entry_hash(
                    seq=entry.seq, timestamp=entry.timestamp, user=entry.user, action=entry.action,
                    entity=entry.entity, entity_id=entry.entity_id, before=entry.before,
                    after=entry.after, prev_hash=entry.prev_hash,
                )
                if recomputed != entry.entry_hash:
                    return False
                expected_prev = entry.entry_hash
            return expected_seq == int(head.seq) and expected_prev == head.dernier_hash
        except (ValueError, NoResultFound):  # horodatage ou JSON illisible, tête absente
            return False
