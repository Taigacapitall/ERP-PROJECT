"""Restauration vérifiée (G4).

``verify`` : restaure dans une base jetable, contrôle, détruit la base jetable.
``restore`` : restaure dans une nouvelle base, contrôle, puis échange les NOMS de base en une seule
transaction PostgreSQL. Le nom servi (``entreprises.nom_base``) et le rôle ne changent pas ; l'ancienne
base est renommée, fermée aux connexions et CONSERVÉE. Rien n'est jamais restauré par-dessus la base en
service, et aucune base conservée n'est supprimée automatiquement.
"""

from __future__ import annotations

import logging
import os
import re
import subprocess
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path
from typing import Any

import psycopg
from psycopg import sql
from sqlalchemy import select
from sqlalchemy.engine import URL, Engine, make_url
from sqlalchemy.orm import Session

from vorpal.plateforme.backup import checks, pg
from vorpal.plateforme.backup.service import BackupBusyError, BackupError, BackupService, Company
from vorpal.plateforme.backup.verification import VERIFIED, VERIFY_FAILED
from vorpal.plateforme.control.models import Entreprise, JournalControle, Sauvegarde
from vorpal.plateforme.security.clock import Clock, as_utc, utc_now
from vorpal.plateforme.security.secrets import SecretBox
from vorpal.plateforme.tenancy.changes_ops import scrub
from vorpal.plateforme.tenancy.maintenance import set_maintenance
from vorpal.plateforme.tenancy.migrator import tenant_lock
from vorpal.plateforme.tenancy.runtime import credentials_context
from vorpal.plateforme.tenancy.strategy import PostgresDedicatedStrategy, validate_identifier

log = logging.getLogger("vorpal.backup")
SWITCHING = "restore.switching"  # écrit AVANT l'échange : ``revert`` fonctionne même après une coupure
SWITCHED = "restore.switched"
REVERTED = "restore.reverted"
RESUMED = "restore.resumed"
DEFAULT_DRAIN_SECONDS = 15.0
_RENAME_ATTEMPTS = 20


class RestoreError(BackupError):
    """Restauration ou vérification refusée (message sans secret)."""


@dataclass(frozen=True)
class Report:
    backup_id: str
    slug: str
    checks: list[checks.Check] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return bool(self.checks) and all(c.status != checks.FAILED for c in self.checks)

    def lines(self) -> list[str]:
        return [f"  [{c.status}] {c.name}" + (f" : {c.detail}" if c.detail else "") for c in self.checks]

    def failures(self) -> str:
        return "; ".join(f"{c.name} : {c.detail}" for c in self.checks if c.status == checks.FAILED)


@dataclass(frozen=True)
class Outcome:
    slug: str
    database: str
    kept: str | None  # ancienne base conservée
    maintenance: bool  # True : l'entreprise reste en maintenance (schéma à mettre à jour)


class RestoreService:
    def __init__(
        self, control: Engine, admin_url: str, box: SecretBox, backups: BackupService,
        *, pg_restore: str = "pg_restore", drain_seconds: float = DEFAULT_DRAIN_SECONDS,
        sleep: Callable[[float], None] = time.sleep, clock: Clock = utc_now,
        fault: Callable[[str], None] = lambda _step: None,
    ) -> None:  # fmt: skip
        self._control, self._box, self.backups, self._clock = control, box, backups, clock
        self._url: URL = make_url(admin_url)
        self._admin_database = self._url.database or "postgres"
        self._strategy = PostgresDedicatedStrategy(admin_url)
        self.pg_restore, self._drain, self._sleep, self._fault = pg_restore, drain_seconds, sleep, fault
        self._known: dict[str, int] | None = None

    # -- outils -----------------------------------------------------------------------------------
    def check_tools(self) -> tuple[int, int]:
        """(version de ``pg_restore``, version du serveur) ; refuse un client plus ancien."""
        client = pg.tool_major(self.pg_restore)
        with self._admin() as conn:
            server = conn.info.server_version // 10000
        if client < server:
            raise RestoreError(f"pg_restore {client} est plus ancien que le serveur {server}.")
        return client, server

    def _admin(self) -> psycopg.Connection[Any]:
        return pg.connect(self._url, self._admin_database)

    def _exists(self, conn: psycopg.Connection[Any], name: str) -> bool:
        return conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (name,)).fetchone() is not None

    def _allow(self, conn: psycopg.Connection[Any], name: str, allowed: bool) -> None:
        conn.execute(
            sql.SQL("ALTER DATABASE {} ALLOW_CONNECTIONS {}").format(
                sql.Identifier(name), sql.SQL("true" if allowed else "false")
            )
        )

    def _drop(self, name: str) -> None:
        with self._admin() as conn:
            conn.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name)))

    # -- sauvegarde et verrous --------------------------------------------------------------------
    def _row(self, backup_id: str) -> Sauvegarde:
        with Session(self._control) as db:
            row = db.get(Sauvegarde, backup_id)
            if row is None or row.statut == "en_cours" or not row.empreinte_sha256:
                raise RestoreError("Sauvegarde inconnue ou non terminée.")
            db.expunge(row)
            return row

    def latest(self, slug: str) -> str:
        company = self.backups.company(slug)
        for row in self.backups.history(company.id):
            if row.statut in ("terminee", "verifiee"):
                return row.id
        raise RestoreError(f"{slug} : aucune sauvegarde réussie.")

    @contextmanager
    def _locked(self, company: Company) -> Iterator[None]:
        """Verrou de sauvegarde (G3), puis ménage des restes."""
        with self.backups.lock(company.id):
            self._drop_leftovers(company)
            yield

    @contextmanager
    def _locked_for_switch(self, company: Company) -> Iterator[None]:
        """Ajoute le verrou de migration (C4) : seules les opérations qui touchent la base servie."""
        with self._locked(company), tenant_lock(self._control, company.id) as got:
            if not got:
                raise BackupBusyError("Une migration de cette entreprise est en cours.")
            yield

    def _temp_prefix(self, company: Company) -> str:
        return f"vbtmp_{company.id.replace('-', '')}_"

    def _drop_leftovers(self, company: Company) -> None:
        """Bases temporaires d'un processus tué (sous verrou : aucune n'est en cours d'usage)."""
        with self._admin() as conn:
            rows = conn.execute(
                "SELECT datname FROM pg_database WHERE starts_with(datname, %s)",
                (self._temp_prefix(company),),
            ).fetchall()
        for (name,) in rows:
            self._drop(str(name))

    def _ensure_role(self, company: Company) -> None:
        """Serveur neuf : recrée le rôle avec le mot de passe enregistré. Un rôle existant est laissé."""
        with self._admin() as conn:
            if conn.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (company.database,)).fetchone():
                return
        with Session(self._control) as db:
            token = db.scalar(select(Entreprise.identifiants_chiffres).where(Entreprise.id == company.id))
        if not token:
            raise RestoreError("Identifiants de l'entreprise absents : rôle impossible à recréer.")
        password = self._box.decrypt_text(token, credentials_context(company.id))
        self._strategy.ensure_role(company.database, password)

    # -- restauration dans une base neuve ---------------------------------------------------------
    def _pg_restore(self, database: str, dump: Path, client: int, server: int) -> None:
        url = self._url
        env = {
            "PATH": os.environ.get("PATH", os.defpath),
            "LC_ALL": "C",
            "PGHOST": url.host or "",
            "PGPORT": str(url.port or 5432),
            "PGUSER": url.username or "",
            "PGPASSWORD": str(url.password or ""),  # jamais dans les arguments
            "PGCONNECT_TIMEOUT": "10",
        }
        env |= {k: v for k, v in os.environ.items() if k.startswith("VORPAL_PG_CONTAINER")}
        if "sslmode" in url.query:
            env["PGSSLMODE"] = str(url.query["sslmode"])
        # pg_restore 17+ envoie « SET transaction_timeout », inconnu d'un serveur 16 (ADR-040).
        newer = client >= 17 and server < 17
        command = [self.pg_restore, "--no-password", f"--dbname={database}"]
        if not newer:
            command += ["--exit-on-error", "--single-transaction"]
        try:
            with dump.open("rb") as source:  # entrée standard : fonctionne aussi via « docker exec »
                done = subprocess.run(
                    command, env=env, stdin=source, capture_output=True,
                    timeout=self.backups.settings.timeout, check=False,
                )  # fmt: skip
        except subprocess.TimeoutExpired:
            raise RestoreError("pg_restore interrompu : délai dépassé.") from None
        if done.returncode == 0:
            return
        messages = done.stderr.decode("utf-8", "replace")
        errors = [line for line in messages.splitlines() if re.match(r"pg_restore(\.exe)?: error:", line)]
        if newer and len(errors) == 1 and 'parameter "transaction_timeout"' in errors[0]:
            return  # seule erreur tolérée ; les contrôles suivent
        first = errors[0] if errors else messages[:300]
        raise RestoreError(f"pg_restore a échoué : {scrub(first, 300)}")

    @contextmanager
    def _restored(self, company: Company, backup_id: str) -> Iterator[tuple[str, Report]]:
        """Base neuve remplie et contrôlée. Elle est détruite à la sortie, sauf si elle a été renommée."""
        client, server = self.check_tools()
        # Empreinte et déchiffrement d'abord : en cas d'échec, rien n'est créé.
        with self.backups.open_backup(backup_id) as (manifest, dump):
            self._fault("ouverture")
            if manifest.get("entreprise_id") != company.id:
                raise RestoreError("Cette sauvegarde appartient à une autre entreprise.")
            if not manifest.get("comptages") or "versions_schema" not in manifest:
                raise RestoreError("Sauvegarde sans comptages : elle ne peut jamais être déclarée vérifiée.")
            if int(manifest.get("client_majeur", 0)) > client:
                raise RestoreError(
                    f"Sauvegarde produite par pg_dump {manifest['client_majeur']} : "
                    f"pg_restore {client} ne sait pas la lire."
                )
            self._ensure_role(company)
            name = validate_identifier(f"{self._temp_prefix(company)}{uuid.uuid4().hex[:8]}")
            try:
                self._strategy.ensure_database(name, company.database)  # propriétaire : le rôle
                self._fault("base_creee")
                self._pg_restore(name, dump, client, server)
                self._fault("restauree")
                if self._known is None:
                    self._known = checks.known_versions()
                known = self._known
                found = checks.run_checks(self._url, name, company.database, manifest, known=lambda: known)
                self._fault("controlee")
                yield name, Report(backup_id, company.slug, found)
            finally:
                self._drop(name)  # sans effet après un renommage

    # -- vérification -----------------------------------------------------------------------------
    def verify(self, backup_id: str) -> Report:
        row = self._row(backup_id)
        company = self.backups.company(entreprise_id=row.entreprise_id)
        self.check_tools()  # outil absent : ce n'est pas la sauvegarde qui est en cause
        with self._locked(company):
            try:
                with self._restored(company, backup_id) as (_, report):
                    pass
            except Exception as exc:
                reason = scrub(str(exc) or type(exc).__name__, 500)
                self._mark(company, backup_id, reason)
                raise RestoreError(reason) from None
            self._mark(company, backup_id, None if report.ok else scrub(report.failures(), 500))
        return report

    def _mark(self, company: Company, backup_id: str, failure: str | None) -> None:
        with Session(self._control) as db:
            row = db.get(Sauvegarde, backup_id)
            if row is None:
                return
            if failure is None:
                if row.statut == "terminee":  # une copie de secours (« echouee ») n'est jamais promue
                    row.statut = "verifiee"
                if row.statut == "verifiee":
                    row.verifiee_le = self._clock()
                action, details = VERIFIED, {"sauvegarde_id": backup_id}
            else:
                if row.statut == "verifiee":
                    row.statut = "terminee"
                row.verifiee_le = None
                action, details = VERIFY_FAILED, {"sauvegarde_id": backup_id, "raison": failure}
                log.error("vérification ÉCHOUÉE pour %s (%s) : %s", company.id, backup_id, failure)
            db.add(JournalControle(acteur_id=None, entreprise_id=company.id, action=action, details=details))
            db.commit()

    def verify_due(self, entreprise_id: str, every: timedelta) -> Report | None:
        """Passage planifié : vérifie la dernière sauvegarde si aucune vérification récente."""
        rows = self.backups.history(entreprise_id)
        now = as_utc(self._clock())
        if any(r.verifiee_le and r.statut == "verifiee" and now - as_utc(r.verifiee_le) < every for r in rows):
            return None
        target = next((r for r in rows if r.statut in ("terminee", "verifiee")), None)
        return None if target is None else self.verify(target.id)

    def dry_run(self, backup_id: str) -> Report:
        """Restaure et contrôle sans rien basculer ni changer le statut."""
        company = self.backups.company(entreprise_id=self._row(backup_id).entreprise_id)
        with self._locked(company), self._restored(company, backup_id) as (_, report):
            return report

    # -- bascule ----------------------------------------------------------------------------------
    def restore(self, backup_id: str, confirm: str) -> Outcome:
        company = self.backups.company(entreprise_id=self._row(backup_id).entreprise_id)
        if confirm != company.slug:
            raise RestoreError(f"Confirmation incorrecte : ajoutez --confirmer {company.slug}")
        with self._locked_for_switch(company), self._restored(company, backup_id) as (new, report):
            if not report.ok:
                self._mark(company, backup_id, scrub(report.failures(), 500))
                raise RestoreError(f"Contrôles en échec, rien n'a été basculé : {report.failures()}")
            return self._switch(company, new, "avant", SWITCHED, {"sauvegarde_id": backup_id})

    def revert(self, slug: str, confirm: str) -> Outcome:
        """Remet en service la base conservée par la dernière bascule (l'actuelle est conservée)."""
        company = self.backups.company(slug)
        if confirm != company.slug:
            raise RestoreError(f"Confirmation incorrecte : ajoutez --confirmer {company.slug}")
        with self._locked_for_switch(company):
            previous = self._previous(company)
            return self._switch(company, previous, "apres", REVERTED, {})

    def _previous(self, company: Company) -> str:
        with Session(self._control) as db:
            entries = db.scalars(
                select(JournalControle.details)
                .where(JournalControle.entreprise_id == company.id, JournalControle.action == SWITCHING)
                .order_by(JournalControle.id.desc())
            ).all()
        with self._admin() as conn:
            for details in entries:
                name = str((details or {}).get("ancienne_base", ""))
                if name and self._exists(conn, name):  # absente : bascule interrompue avant l'échange
                    return validate_identifier(name)
        raise RestoreError(f"{company.slug} : aucune base précédente à remettre en service.")

    def kept_databases(self, slug: str) -> list[str]:
        company = self.backups.company(slug)
        pattern = re.compile(rf"^{re.escape(company.database[:35])}__(avant|apres)_\d{{14}}_[0-9a-f]{{4}}$")
        with self._admin() as conn:
            rows = conn.execute("SELECT datname FROM pg_database ORDER BY 1").fetchall()
        return [str(r[0]) for r in rows if pattern.match(str(r[0]))]

    def _maintenance(self, company: Company) -> bool:
        with Session(self._control) as db:
            return bool(db.scalar(select(Entreprise.maintenance).where(Entreprise.id == company.id)))

    def _journal(self, company: Company, action: str, details: dict[str, Any]) -> None:
        with Session(self._control) as db:
            db.add(JournalControle(acteur_id=None, entreprise_id=company.id, action=action, details=details))
            db.commit()

    def outdated(self, company: Company) -> list[str]:
        """Modules actifs dont le schéma de la base servie est en retard sur le code."""
        known = self._known = self._known or checks.known_versions()
        with Session(self._control) as db:
            active = db.scalar(select(Entreprise.modules_actifs).where(Entreprise.id == company.id))
        with pg.connect(self._url, company.database) as conn:
            versions = pg.describe(conn)["versions_schema"]
        wanted = {"plateforme", *(active or [])}
        return sorted(m for m in wanted if m in known and versions.get(m, 0) < known[m])

    def _switch(
        self, company: Company, incoming: str, suffix: str, action: str, details: dict[str, Any]
    ) -> Outcome:
        current = company.database
        stamp = f"{as_utc(self._clock()):%Y%m%d%H%M%S}_{uuid.uuid4().hex[:4]}"
        aside = validate_identifier(f"{current[:35]}__{suffix}_{stamp}")
        was_in_maintenance = self._maintenance(company)
        with self._admin() as conn:
            had_current = self._exists(conn, current)  # absente : reprise après perte de la base
        kept = aside if had_current else None
        details = {**details, "base": current, "ancienne_base": kept, "nouvelle_base": incoming}
        switched = False
        set_maintenance(self._control, company.id, True)
        try:
            self._fault("maintenance")
            self._sleep(self._drain)
            self._journal(company, SWITCHING, details)
            self._swap(current, incoming, kept)
            switched = True
            self._fault("bascule")
            self._journal(company, action, details)
        finally:
            # La maintenance n'est levée que sur un état cohérent : la base servie existe et est ouverte.
            stays = self._release(company, switched, was_in_maintenance)
        return Outcome(company.slug, current, kept, stays)

    def _release(self, company: Company, switched: bool, was_in_maintenance: bool) -> bool:
        try:
            if switched:
                stays = bool(self.outdated(company))
            else:
                with pg.connect(self._url, company.database):
                    pass
                stays = was_in_maintenance
        except Exception as exc:
            log.error("%s : maintenance conservée (%s).", company.slug, type(exc).__name__)  # noqa: TRY400
            return True
        set_maintenance(self._control, company.id, stays)
        return stays

    def _terminate(self, conn: psycopg.Connection[Any], *names: str) -> None:
        conn.execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
            "WHERE datname = ANY(%s) AND pid <> pg_backend_pid() "
            # G6 : seuls les processus que l'administrateur (non superutilisateur) a le droit
            # d'arrêter ; un processus système (autovacuum) ferait échouer toute la requête.
            "AND pg_has_role(usesysid, 'USAGE')",
            (list(names),),
        )

    def _swap(self, current: str, incoming: str, aside: str | None) -> None:
        """``current`` -> ``aside`` et ``incoming`` -> ``current`` dans UNE transaction PostgreSQL."""
        with self._admin() as conn:
            targets = [current, incoming] if aside else [incoming]
            try:
                for name in targets:
                    self._allow(conn, name, False)
                self._fault("fermee")
                for attempt in range(_RENAME_ATTEMPTS):
                    self._terminate(conn, *targets)
                    try:
                        with conn.transaction():
                            if aside:
                                self._rename(conn, current, aside)  # reste fermée aux connexions
                            self._fault("renommage")
                            self._rename(conn, incoming, current)
                            self._allow(conn, current, True)
                    except psycopg.errors.ObjectInUse:
                        if attempt == _RENAME_ATTEMPTS - 1:
                            raise RestoreError("Base encore utilisée : bascule abandonnée.") from None
                        time.sleep(0.25)
                    else:
                        return
            except BaseException:
                # Transaction annulée : on rouvre la base servie. L'autre reste fermée (base conservée)
                # ou sera détruite (base temporaire).
                if aside and self._exists(conn, current):
                    self._allow(conn, current, True)
                raise

    def _rename(self, conn: psycopg.Connection[Any], old: str, new: str) -> None:
        conn.execute(
            sql.SQL("ALTER DATABASE {} RENAME TO {}").format(sql.Identifier(old), sql.Identifier(new))
        )

    # -- reprise après un processus tué -----------------------------------------------------------
    def resume(self, slug: str) -> bool:
        """Rouvre la base servie et lève la maintenance si l'état est cohérent. Renvoie son état."""
        company = self.backups.company(slug)
        with self._locked_for_switch(company):
            with self._admin() as conn:
                if not self._exists(conn, company.database):
                    raise RestoreError(f"{slug} : base {company.database} absente, restaurez une sauvegarde.")
                self._allow(conn, company.database, True)
            late = self.outdated(company)
            set_maintenance(self._control, company.id, bool(late))
            self._journal(company, RESUMED, {"en_retard": late})
            return bool(late)
