"""Sauvegarde d'une entreprise : instantané, ``pg_dump``, chiffrement, copie, conservation.

``open_backup`` est l'interface de lecture destinée à G4 : empreinte relue, déchiffrement authentifié,
dump en clair dans un fichier 0600 effacé à la sortie du bloc, même en cas d'erreur.
"""

from __future__ import annotations

import csv
import hashlib
import io
import logging
import shutil
import tempfile
import uuid
import zipfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import timedelta
from pathlib import Path
from typing import Any

from psycopg import sql
from sqlalchemy import select
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.orm import Session

from vorpal.plateforme.backup import pg
from vorpal.plateforme.backup.crypto import BackupFileError, read_encrypted, write_encrypted
from vorpal.plateforme.backup.policy import (
    POLICY_ACTION,
    SAFETY_EVERY,
    SUCCESS,
    Policy,
    kept,
    read_policy,
)
from vorpal.plateforme.backup.settings import BackupSettings
from vorpal.plateforme.backup.store import DirectoryStore, file_sha256
from vorpal.plateforme.control.models import Entreprise, JournalControle, Sauvegarde
from vorpal.plateforme.security.clock import Clock, as_utc, utc_now
from vorpal.plateforme.security.secrets import SecretBox
from vorpal.plateforme.tenancy.changes_ops import scrub

log = logging.getLogger("vorpal.backup")
FAILED_KEPT = timedelta(days=30)
# Présent à la racine du stockage distant : s'il manque, le dossier n'est pas monté.
OFFSITE_MARKER = ".vorpal-hors-serveur"


class BackupError(Exception):
    """Sauvegarde impossible ou illisible (message sans secret)."""


class BackupBusyError(BackupError):
    """Une autre opération de sauvegarde ou de restauration tient l'entreprise."""


class OffsiteError(BackupError):
    """Copie locale complète, copie hors serveur en échec."""

    def __init__(self, message: str, size: int, sha256: str) -> None:
        super().__init__(message)
        self.size, self.sha256 = size, sha256


@dataclass(frozen=True)
class Company:
    id: str
    slug: str
    database: str


@dataclass(frozen=True)
class BackupInfo:
    id: str
    entreprise_id: str
    key: str
    size: int
    sha256: str


def _context(backup_id: str, entreprise_id: str) -> str:
    return f"sauvegarde:{entreprise_id}:{backup_id}"


class BackupService:
    def __init__(
        self, control: Engine, admin_url: str, box: SecretBox, settings: BackupSettings,
        *, clock: Clock = utc_now,
    ) -> None:  # fmt: skip
        self._control, self._box, self.settings, self._clock = control, box, settings, clock
        self._url = make_url(admin_url)
        self._admin_database = self._url.database or "postgres"
        self.store = DirectoryStore(settings.directory)
        self.offsite = DirectoryStore(settings.offsite) if settings.offsite else None

    # -- entreprises et verrou --------------------------------------------------------------------
    def company(self, slug: str | None = None, *, entreprise_id: str | None = None) -> Company:
        where = Entreprise.slug == slug if slug is not None else Entreprise.id == entreprise_id
        with Session(self._control) as db:
            row = db.scalars(select(Entreprise).where(where)).one_or_none()
            if row is None:
                raise BackupError("Entreprise inconnue.")
            if row.etat_provisionnement != "termine" or not row.nom_base:
                raise BackupError(f"Entreprise {row.slug} : base non provisionnée.")
            return Company(row.id, row.slug, row.nom_base)

    def provisioned(self) -> list[str]:
        with Session(self._control) as db:
            return list(
                db.scalars(
                    select(Entreprise.slug)
                    .where(Entreprise.etat_provisionnement == "termine")
                    .order_by(Entreprise.slug)
                )
            )

    @contextmanager
    def lock(self, entreprise_id: str) -> Iterator[None]:
        """Verrou consultatif par entreprise (partagé avec G4). Libéré si le processus meurt."""
        key = int.from_bytes(hashlib.sha256(f"backup:{entreprise_id}".encode()).digest()[:8], "big", signed=True)
        with pg.connect(self._url, self._admin_database) as conn:
            row = conn.execute("SELECT pg_try_advisory_lock(%s)", (key,)).fetchone()
            if row is None or not row[0]:
                raise BackupBusyError("Une sauvegarde ou une restauration est déjà en cours.")
            yield

    def _journal(self, db: Session, entreprise_id: str, action: str, details: dict[str, Any]) -> None:
        db.add(JournalControle(acteur_id=None, entreprise_id=entreprise_id, action=action, details=details))

    # -- sauvegarde -------------------------------------------------------------------------------
    def run_scheduled(self, entreprise_id: str) -> BackupInfo | None:
        """Passage quotidien. Automatique désactivée : sauvegarde de sécurité tous les 7 jours."""
        now = as_utc(self._clock())
        with Session(self._control) as db:
            if not read_policy(db, entreprise_id).auto:
                recent = any(
                    now - as_utc(b.cree_le) < SAFETY_EVERY for b in self._rows(db, entreprise_id, SUCCESS)
                )
                if recent:
                    return None
        return self.backup(self.company(entreprise_id=entreprise_id))

    def backup(self, company: Company) -> BackupInfo:
        with self.lock(company.id):
            self._close_orphans(company.id)
            now = as_utc(self._clock())
            backup_id = str(uuid.uuid4())
            key = f"{company.id}/{now:%Y%m%dT%H%M%SZ}-{backup_id}.vbk"
            with Session(self._control) as db:
                db.add(Sauvegarde(id=backup_id, entreprise_id=company.id, chemin=key, cree_le=now))
                db.commit()
            try:
                size, digest = self._produce(company, backup_id, key, now.isoformat())
            except BaseException as exc:
                message = scrub(str(exc) or type(exc).__name__, 500)
                rescue = exc if isinstance(exc, OffsiteError) else None
                self._finish(
                    company, backup_id, "echouee", "backup.failed", {"erreur": message},
                    size=rescue.size if rescue else None, digest=rescue.sha256 if rescue else None,
                )  # fmt: skip
                if rescue is not None:
                    self._drop_older_failed_files(company.id, keep=backup_id)
                log.error("sauvegarde échouée pour %s : %s", company.id, message)  # noqa: TRY400 (pas de trace : secrets)
                if not isinstance(exc, Exception):
                    raise
                raise BackupError(message) from None
            self._finish(
                company, backup_id, "terminee", "backup.succeeded",
                {"octets": size, "hors_serveur": self.offsite is not None}, size=size, digest=digest,
            )  # fmt: skip
            try:
                self._apply_retention(company.id)
            except Exception as exc:  # la sauvegarde est faite : la purge sera refaite au passage suivant
                log.error("conservation non appliquée pour %s (%s)", company.id, type(exc).__name__)  # noqa: TRY400
            return BackupInfo(backup_id, company.id, key, size, digest)

    def _produce(self, company: Company, backup_id: str, key: str, created: str) -> tuple[int, str]:
        client = pg.tool_major(self.settings.pg_dump)
        final = self.store.prepare(key)
        partial = final.with_name(final.name + ".partial")
        try:
            with pg.snapshot(self._url, company.database) as (conn, snapshot_id):
                facts = pg.describe(conn)
                if client < facts["serveur_majeur"]:
                    raise pg.PgToolError(
                        f"pg_dump {client} est plus ancien que le serveur {facts['serveur_majeur']}."
                    )
                manifest = {
                    "format": 1, "sauvegarde_id": backup_id, "entreprise_id": company.id,
                    "slug": company.slug, "base": company.database, "cree_le": created,
                    "client_majeur": client, **facts,
                }  # fmt: skip
                stream = pg.dump(
                    self.settings.pg_dump, self._url, company.database, snapshot_id, self.settings.timeout
                )
                try:
                    with partial.open("xb") as out:
                        partial.chmod(0o600)
                        write_encrypted(out, self._box, _context(backup_id, company.id), manifest, stream)
                finally:
                    stream.close()  # type: ignore[attr-defined]
            partial.replace(final)
        finally:
            partial.unlink(missing_ok=True)
        size, digest = final.stat().st_size, file_sha256(final)
        if self.offsite is not None:
            try:
                self._copy_offsite(self.offsite, key, final, digest)
            except (OSError, BackupError) as exc:
                raise OffsiteError(
                    f"Copie hors serveur en échec (copie locale conservée) : {exc}", size, digest
                ) from None
        return size, digest

    def _copy_offsite(self, offsite: DirectoryStore, key: str, source: Path, digest: str) -> None:
        if not (offsite.root / OFFSITE_MARKER).is_file():
            raise BackupError(f"{OFFSITE_MARKER} absent : le dossier distant n'est pas monté.")
        offsite.put(key, source)
        if offsite.sha256(key) != digest:
            offsite.delete(key)
            raise BackupError("La copie distante ne correspond pas à l'original.")

    def _drop_older_failed_files(self, entreprise_id: str, *, keep: str) -> None:
        """Stockage distant en panne : une seule copie de secours locale par entreprise."""
        with Session(self._control) as db:
            for row in self._rows(db, entreprise_id, ("echouee",)):
                if row.id != keep:
                    self.store.delete(row.chemin)
                    row.empreinte_sha256 = row.taille_octets = None
            db.commit()

    def _finish(
        self, company: Company, backup_id: str, status: str, action: str, details: dict[str, Any],
        *, size: int | None = None, digest: str | None = None,
    ) -> None:  # fmt: skip
        with Session(self._control) as db:
            row = db.get(Sauvegarde, backup_id)
            if row is not None:
                row.statut, row.taille_octets, row.empreinte_sha256 = status, size, digest
            self._journal(db, company.id, action, {"sauvegarde_id": backup_id, **details})
            db.commit()

    def _close_orphans(self, entreprise_id: str) -> None:
        """Sous verrou : une ligne ``en_cours`` vient forcément d'un processus mort."""
        with Session(self._control) as db:
            for row in self._rows(db, entreprise_id, ("en_cours",)):
                row.statut = "echouee"
                partial = self.store.path(row.chemin + ".partial")
                partial.unlink(missing_ok=True)
                self._journal(db, entreprise_id, "backup.failed", {"sauvegarde_id": row.id, "erreur": "interrompue"})
            db.commit()

    # -- consultation et conservation -------------------------------------------------------------
    def _rows(self, db: Session, entreprise_id: str, statuses: tuple[str, ...] | None = None) -> list[Sauvegarde]:
        query = select(Sauvegarde).where(Sauvegarde.entreprise_id == entreprise_id)
        if statuses:
            query = query.where(Sauvegarde.statut.in_(statuses))
        return list(db.scalars(query.order_by(Sauvegarde.cree_le.desc())))

    def history(self, entreprise_id: str) -> list[Sauvegarde]:
        with Session(self._control) as db:
            return self._rows(db, entreprise_id)

    def policy(self, entreprise_id: str) -> Policy:
        with Session(self._control) as db:
            return read_policy(db, entreprise_id)

    def set_policy(self, entreprise_id: str, policy: Policy) -> None:
        with Session(self._control) as db:
            self._journal(db, entreprise_id, POLICY_ACTION, asdict(policy))
            db.commit()

    def _apply_retention(self, entreprise_id: str) -> int:
        now = as_utc(self._clock())
        removed = 0
        with Session(self._control) as db:
            rows = self._rows(db, entreprise_id)
            success = [r for r in rows if r.statut in SUCCESS]
            keep = kept(success, read_policy(db, entreprise_id))
            doomed = [r for r in success if r.id not in keep]
            doomed += [r for r in rows if r.statut == "echouee" and now - as_utc(r.cree_le) > FAILED_KEPT]
            for row in doomed:
                self.store.delete(row.chemin)
                if self.offsite is not None:
                    self.offsite.delete(row.chemin)
                self._journal(db, entreprise_id, "backup.purged", {"sauvegarde_id": row.id})
                db.delete(row)
                db.commit()
                removed += 1
        return removed

    # -- lecture ----------------------------------------------------------------------------------
    @contextmanager
    def open_backup(self, backup_id: str) -> Iterator[tuple[dict[str, Any], Path]]:
        """(manifeste, dump ``pg_restore`` en clair). Essaie la copie locale puis la copie distante."""
        with Session(self._control) as db:
            row = db.get(Sauvegarde, backup_id)
            # « echouee » avec empreinte : copie locale de secours (distant en panne).
            if row is None or row.statut == "en_cours" or not row.empreinte_sha256:
                raise BackupError("Sauvegarde inconnue ou non terminée.")
            key, expected, entreprise_id = row.chemin, row.empreinte_sha256, row.entreprise_id
        with tempfile.TemporaryDirectory(prefix="vorpal-backup-") as folder:  # 0700, toujours effacé
            sealed, plain = Path(folder) / "sealed.vbk", Path(folder) / "dump"
            for store in (self.store, self.offsite):
                if store is None:
                    continue
                try:
                    store.fetch(key, sealed)
                except OSError:
                    continue
                if file_sha256(sealed) == expected:
                    break
                sealed.unlink()
            if not sealed.exists():
                raise BackupError("Fichier absent ou empreinte différente : sauvegarde refusée.")
            try:
                with sealed.open("rb") as source, plain.open("xb") as out:
                    plain.chmod(0o600)
                    manifest, chunks = read_encrypted(source, self._box, _context(backup_id, entreprise_id))
                    for chunk in chunks:
                        out.write(chunk)
            except BackupFileError as exc:
                raise BackupError(str(exc)) from None
            yield manifest, plain

    # -- export complet et capacité ---------------------------------------------------------------
    def export(self, company: Company, destination: Path) -> int:
        """ZIP NON CHIFFRÉ : un CSV par table, même instantané. Renvoie le nombre de tables."""
        partial = destination.with_name(destination.name + ".partial")
        try:
            with pg.snapshot(self._url, company.database) as (conn, _), partial.open("xb") as raw:
                partial.chmod(0o600)
                with zipfile.ZipFile(raw, "w", zipfile.ZIP_DEFLATED) as archive:
                    tables = pg.list_tables(conn)
                    for schema, table in tables:
                        query = sql.SQL("COPY (SELECT * FROM {}) TO STDOUT (FORMAT csv, HEADER)").format(
                            sql.Identifier(schema, table)
                        )
                        with conn.cursor().copy(query) as copy, archive.open(f"{schema}.{table}.csv", "w") as entry:
                            for block in copy:
                                entry.write(bytes(block))
                    listing = io.StringIO()
                    csv.writer(listing).writerows([["schema", "table"], *tables])
                    archive.writestr("tables.csv", listing.getvalue())
            partial.replace(destination)
        finally:
            partial.unlink(missing_ok=True)
        with Session(self._control) as db:
            self._journal(db, company.id, "backup.export", {"tables": len(tables)})
            db.commit()
        return len(tables)

    def capacity(self) -> dict[str, int]:
        """Octets prévus à conservation pleine (dernière taille x emplacements), et libres."""
        needed = 0
        with Session(self._control) as db:
            for entreprise_id in db.scalars(select(Entreprise.id)):
                success = self._rows(db, entreprise_id, SUCCESS)
                if success:
                    p = read_policy(db, entreprise_id)
                    needed += (success[0].taille_octets or 0) * (p.daily + p.weekly + p.monthly)
        self.settings.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        return {"prevus": needed, "libres": shutil.disk_usage(self.settings.directory).free}
