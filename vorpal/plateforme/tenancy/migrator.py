"""Mise à jour du schéma de toutes les entreprises (brique C4, ADR-026).

    python -m vorpal.plateforme.tenancy.migrator status [--tenant SLUG ...] [--json]
    python -m vorpal.plateforme.tenancy.migrator migrate-tenants --sauvegarde-confirmee [--tenant SLUG ...]
    python -m vorpal.plateforme.tenancy.migrator maintenance off --tenant SLUG

Pour chaque entreprise, dans l'ordre : verrou exclusif, contrôle préalable sans écriture (identifiants,
connexion), mode maintenance, attente des requêtes en cours, puis la même séquence que le
provisionnement (``apply_schema``, ``install`` de chaque module activé, ``install_change_tracking``).
Chaque étape est tracée dans ``tenant_migrations``. Succès : la maintenance est levée. Échec après la
mise en maintenance : elle reste (échec fermé) ; relancer reprend. Un échec n'arrête jamais les autres
entreprises. Aucun retour arrière automatique : la sauvegarde est le filet.

``status`` n'écrit rien, ni dans la base de contrôle ni dans les bases d'entreprise.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import threading
import time
import uuid
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, inspect, select, text, update
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.orm import Session

from vorpal.core.audit import AuditLog
from vorpal.core.config import AppConfig
from vorpal.core.context import AppContext
from vorpal.core.db import SchemaMigrationManager
from vorpal.core.errors import VorpalError
from vorpal.core.events import EventBus, InMemoryEventStore
from vorpal.core.module import BaseModule
from vorpal.core.security import AuthorizationService
from vorpal.core.services import ServiceRegistry
from vorpal.plateforme.audit.changes import install_change_tracking
from vorpal.plateforme.audit.schema import LATEST_TENANT_VERSION, MODULE_NAME, apply_schema
from vorpal.plateforme.catalog import CatalogEntry, load_catalog, load_modules
from vorpal.plateforme.control import migrate
from vorpal.plateforme.control.models import Entreprise, JournalControle, MigrationEntreprise
from vorpal.plateforme.security.secrets import KeyRing, SecretBox
from vorpal.plateforme.tenancy.changes_ops import scrub
from vorpal.plateforme.tenancy.maintenance import set_maintenance
from vorpal.plateforme.tenancy.provisioner import ModuleFactory, default_module_factory
from vorpal.plateforme.tenancy.runtime import credentials_context
from vorpal.plateforme.tenancy.strategy import PostgresDedicatedStrategy, TenantStrategy

MODULE_SUIVI = "suivi_changements"
MODULE_TOUS = "*"  # ligne de suivi qui concerne l'entreprise entière (ignorée, contrôle préalable)
DEFAULT_DRAIN_SECONDS = 15.0
_LOCK_CLASS = 7_007_004  # premier entier du verrou consultatif PostgreSQL (un par entreprise)
_OK = ("reussie", "inchangee")

log = logging.getLogger("vorpal.plateforme.tenancy.migrator")


class MigratorError(VorpalError):
    """La commande ne peut pas commencer (``code`` stable)."""


@dataclass(frozen=True)
class ModuleResult:
    module: str
    statut: str  # reussie | inchangee | echouee
    version_avant: int | None = None
    version_apres: int | None = None
    erreur: str = ""


@dataclass
class TenantResult:
    slug: str
    outcome: str  # migree | inchangee | echouee | ignoree | verrouillee
    detail: str = ""
    maintenance: bool = False
    modules: list[ModuleResult] = field(default_factory=list)

    def line(self) -> str:
        parts = ", ".join(
            f"{m.module}:{m.statut}"
            + (f"(v{m.version_avant or 0}->v{m.version_apres or 0})" if m.version_apres else "")
            for m in self.modules
        )
        flag = " [MAINTENANCE]" if self.maintenance else ""
        return f"{self.slug:<24} {self.outcome:<12}{flag} {parts}  {self.detail}".rstrip()


@dataclass(frozen=True)
class TenantStatus:
    slug: str
    statut: str
    provisionnement: str
    maintenance: bool
    versions: dict[str, int]
    plateforme_attendue: int
    derniere_execution: dict[str, str]  # module -> statut de la dernière exécution
    erreur: str = ""

    def line(self) -> str:
        versions = ", ".join(f"{k}=v{v}" for k, v in sorted(self.versions.items())) or "-"
        last = ", ".join(f"{k}:{v}" for k, v in self.derniere_execution.items()) or "jamais"
        flag = " [MAINTENANCE]" if self.maintenance else ""
        return (
            f"{self.slug:<24} {self.statut:<10}{flag} schéma : {versions} "
            f"(plateforme attendue v{self.plateforme_attendue}) | dernière migration : {last}"
            + (f" | {self.erreur}" if self.erreur else "")
        )


@dataclass(frozen=True)
class _Company:
    entreprise_id: str
    slug: str
    statut: str
    etat: str
    nom_base: str | None
    token: str | None = field(repr=False)
    modules: tuple[str, ...] = ()
    maintenance: bool = False


def exit_code(results: Sequence[TenantResult]) -> int:
    """1 si au moins une entreprise n'a pas pu être mise à jour (échec ou verrou déjà pris)."""
    return 1 if any(r.outcome in ("echouee", "verrouillee") for r in results) else 0


def check_control_up_to_date(control: Engine) -> None:
    """Refuse de commencer si la base de contrôle n'est pas à la dernière révision (lecture seule)."""
    config = Config()
    config.set_main_option("script_location", str(migrate.MIGRATIONS_DIR))
    expected = ScriptDirectory.from_config(config).get_current_head()
    current = migrate.current_revision(control)
    if current != expected:
        raise MigratorError(
            f"Base de contrôle en révision {current!r}, attendue {expected!r} : la mettre à jour d'abord.",
            code="control_outdated",
        )


def read_versions(engine: Engine) -> dict[str, int]:
    """Versions de schéma d'une base d'entreprise, SANS écriture (``SchemaMigrationManager`` crée sa
    table à la construction : on ne l'utilise pas ici)."""
    if not inspect(engine).has_table("vorpal_schema_versions"):
        return {}
    with engine.connect() as conn:
        rows = conn.execute(text("SELECT module_name, version FROM vorpal_schema_versions"))
        return {str(name): int(version) for name, version in rows}


def _adopt_platform_step_1(engine: Engine) -> None:
    """Rejeu après une coupure entre l'étape 1 et l'écriture de sa version.

    ``SchemaMigrationManager.apply`` écrit la version dans une AUTRE transaction que l'étape, et l'étape 1
    de ``plateforme`` n'est pas rejouable (ligne de tête, fonction, trigger). La ligne de tête étant posée
    dans la même transaction que les triggers, sa présence prouve que l'étape est faite : on inscrit la
    version 1 sans rejouer.
    """
    if read_versions(engine).get(MODULE_NAME, 0) != 0:
        return
    if not inspect(engine).has_table("plateforme_audit_tete"):
        return
    with engine.connect() as conn:
        done = conn.execute(text("SELECT 1 FROM plateforme_audit_tete WHERE id = 1")).first()
    if done is not None:
        SchemaMigrationManager(engine).apply(MODULE_NAME, {1: lambda _engine: None})


@contextmanager
def tenant_lock(control: Engine, entreprise_id: str) -> Iterator[bool]:
    """Verrou exclusif NON BLOQUANT sur une entreprise, entre processus. Rend ``False`` s'il est pris.

    PostgreSQL : verrou consultatif de session (libéré aussi si le processus meurt). SQLite (tests,
    développement) : ``flock`` sur un fichier voisin de la base de contrôle.
    """
    if control.dialect.name == "postgresql":
        with control.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
            params = {"c": _LOCK_CLASS, "k": entreprise_id}
            got = bool(conn.scalar(text("SELECT pg_try_advisory_lock(:c, hashtext(:k))"), params))
            try:
                yield got
            finally:
                if got:
                    try:
                        conn.execute(text("SELECT pg_advisory_unlock(:c, hashtext(:k))"), params)
                    except Exception:
                        conn.invalidate()  # fermer la connexion libère le verrou
        return
    database = control.url.database
    if not database or database == ":memory:":
        raise MigratorError("Base de contrôle en mémoire : verrou impossible.", code="lock_unsupported")
    import fcntl  # POSIX seulement ; la production est PostgreSQL

    with open(f"{database}.{entreprise_id}.lock", "a", encoding="utf-8") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            yield False
            return
        try:
            yield True
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


class TenantMigrator:
    def __init__(
        self,
        control: Engine,
        strategy: TenantStrategy,
        secret_box: SecretBox,
        entries: list[CatalogEntry],
        *,
        module_factory: ModuleFactory = default_module_factory,
        drain_seconds: float = DEFAULT_DRAIN_SECONDS,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        if drain_seconds < 0:
            raise MigratorError("Le délai ne peut pas être négatif.", code="invalid_delay")
        self._control = control
        self._strategy = strategy
        self._box = secret_box
        self._entries = entries
        self._by_name = {e.name: e for e in entries}
        self._factory = module_factory
        self._drain = drain_seconds
        self._sleep = sleep
        self._clock = clock
        self._loaded: dict[str, type[BaseModule]] | None = None
        self._guard = threading.Lock()

    # -- API publique ---------------------------------------------------------------------------
    def migrate(self, only: Sequence[str] | None = None) -> list[TenantResult]:
        check_control_up_to_date(self._control)
        execution_id = str(uuid.uuid4())
        companies = self._companies(only)
        results = [
            TenantResult(slug, "echouee", "entreprise inconnue")
            for slug in sorted(set(only or ()) - {c.slug for c in companies})
        ]
        for company in companies:
            try:
                results.append(self._one(company.entreprise_id, company.slug, execution_id))
            except Exception as exc:  # un échec n'arrête jamais les autres entreprises
                detail = self._clean(exc)
                log.warning("%s : %s", company.slug, detail)
                results.append(TenantResult(company.slug, "echouee", detail))
        return results

    def status(self, only: Sequence[str] | None = None) -> list[TenantStatus]:
        check_control_up_to_date(self._control)
        found = self._companies(only)
        unknown = sorted(set(only or ()) - {c.slug for c in found})
        if unknown:
            raise MigratorError(f"Entreprise inconnue : {', '.join(unknown)}.", code="company_not_found")
        return [self._status_of(c) for c in found]

    def maintenance_off(self, slug: str) -> bool:
        """Lève la maintenance à la main. ``False`` si elle n'était pas active."""
        check_control_up_to_date(self._control)
        found = self._companies([slug])
        if not found:
            raise MigratorError(f"Entreprise inconnue : {slug}.", code="company_not_found")
        entreprise_id = found[0].entreprise_id
        with tenant_lock(self._control, entreprise_id) as got:
            if not got:
                raise MigratorError(
                    "Une migration de cette entreprise est en cours.", code="migration_in_progress"
                )
            if not self._company(entreprise_id).maintenance:
                return False
            set_maintenance(self._control, entreprise_id, False)
            with Session(self._control) as db:
                db.add(
                    JournalControle(
                        entreprise_id=entreprise_id,
                        action="tenancy.maintenance.off",
                        details={"origine": "commande"},
                    )
                )
                db.commit()
        return True

    # -- une entreprise -------------------------------------------------------------------------
    def _one(self, entreprise_id: str, slug: str, execution_id: str) -> TenantResult:
        with tenant_lock(self._control, entreprise_id) as got:
            if not got:
                return TenantResult(slug, "verrouillee", "migration déjà en cours ailleurs")
            company = self._company(entreprise_id)  # relu SOUS le verrou
            self._close_interrupted(entreprise_id)
            why = self._ignore_reason(company)
            if why is not None:
                self._record(execution_id, entreprise_id, ModuleResult(MODULE_TOUS, "echouee"), "ignoree", why)
                return TenantResult(slug, "ignoree", why, company.maintenance)
            return self._migrate_company(company, execution_id)

    @staticmethod
    def _ignore_reason(company: _Company) -> str | None:
        if company.statut == "archivee":
            return "entreprise archivée"
        if company.etat != "termine":
            return f"provisionnement non terminé ({company.etat})"
        if not company.nom_base or not company.token:
            return "base ou identifiants absents"
        return None

    def _migrate_company(self, company: _Company, execution_id: str) -> TenantResult:
        assert company.nom_base and company.token  # garanti par _ignore_reason
        password = ""
        engine: Engine | None = None
        try:
            # Contrôle préalable sans écriture : une clé maître fausse ou un serveur arrêté ne doit pas
            # mettre toutes les entreprises en maintenance.
            try:
                password = self._box.decrypt_text(company.token, credentials_context(company.entreprise_id))
                engine = self._strategy.connect(company.nom_base, password)
                read_versions(engine)
            except Exception as exc:
                detail = "contrôle préalable : " + self._clean(exc, password)
                self._record(
                    execution_id, company.entreprise_id, ModuleResult(MODULE_TOUS, "echouee"), "echouee", detail
                )
                return TenantResult(company.slug, "echouee", detail, company.maintenance)

            set_maintenance(self._control, company.entreprise_id, True)
            self._sleep(self._drain)
            done: list[ModuleResult] = []
            try:
                self._apply(engine, company, execution_id, password, done)
            except Exception as exc:
                detail = self._clean(exc, password)
                return TenantResult(company.slug, "echouee", detail, True, done)
            if any(m.statut not in _OK for m in done):
                failed = "; ".join(f"{m.module} : {m.erreur}" for m in done if m.statut not in _OK)
                return TenantResult(company.slug, "echouee", failed, True, done)
            set_maintenance(self._control, company.entreprise_id, False)
            changed = any(m.statut == "reussie" for m in done)
            return TenantResult(company.slug, "migree" if changed else "inchangee", "", False, done)
        finally:
            if engine is not None:
                engine.dispose()

    def _apply(
        self,
        engine: Engine,
        company: _Company,
        execution_id: str,
        password: str,
        done: list[ModuleResult],
    ) -> None:
        def step(module: str, action: Callable[[], bool | None]) -> None:
            before = read_versions(engine).get(module)
            row = self._start(execution_id, company.entreprise_id, module, before)
            try:
                changed = action()
                after = read_versions(engine).get(module)
            except Exception as exc:
                detail = self._clean(exc, password)
                try:
                    after = read_versions(engine).get(module)
                except Exception:
                    after = None
                done.append(ModuleResult(module, "echouee", before, after, detail))
                self._finish(row, "echouee", after, detail)
                raise
            statut = "reussie" if (changed or before != after) else "inchangee"
            done.append(ModuleResult(module, statut, before, after))
            self._finish(row, statut, after, "")

        def platform() -> None:
            _adopt_platform_step_1(engine)
            apply_schema(engine)

        step(MODULE_NAME, platform)
        installable, refused = self._plan(company.modules)
        for name, reason in refused.items():
            why = f"module non installable : {reason}"
            done.append(ModuleResult(name, "echouee", erreur=why))
            self._record(execution_id, company.entreprise_id, done[-1], "echouee", why)
        context = self._context(engine)
        for name in installable:
            loaded = self._load()

            def install(name: str = name, loaded: dict[str, type[BaseModule]] = loaded) -> None:
                self._factory(self._by_name[name], loaded[name]).install(context)

            step(name, install)

        def tracking() -> bool:
            return any(r.status == "installed" for r in install_change_tracking(engine))

        step(MODULE_SUIVI, tracking)

    def _plan(self, wanted: Sequence[str]) -> tuple[list[str], dict[str, str]]:
        """Modules installables, dépendances d'abord ; les autres avec la raison."""
        loaded = self._load()
        refused: dict[str, str] = {}
        remaining: list[str] = []
        for name in wanted:
            entry = self._by_name.get(name)
            if entry is None:
                refused[name] = "absent du catalogue"
            elif entry.is_archived:
                refused[name] = "archivé"
            elif name not in loaded:
                refused[name] = "import impossible"
            else:
                try:
                    self._factory(entry, loaded[name])
                except Exception as exc:
                    refused[name] = self._clean(exc)
                else:
                    remaining.append(name)
        ordered: list[str] = []
        while remaining:
            ready = [n for n in remaining if all(d in ordered for d in self._by_name[n].depends)]
            if not ready:
                refused.update({n: "dépendance indisponible" for n in remaining})
                break
            ordered.append(ready[0])
            remaining.remove(ready[0])
        return ordered, refused

    def _context(self, engine: Engine) -> AppContext:
        """Même contexte minimal que ``TenantProvisioner`` pour ``module.install``."""
        return AppContext(
            event_bus=EventBus(store=InMemoryEventStore()),
            services=ServiceRegistry(),
            config=AppConfig(db_url=engine.url.render_as_string(hide_password=True)),
            db=engine,
            audit=AuditLog(),
            authz=AuthorizationService(),
            clock=self._clock,
        )

    def _load(self) -> dict[str, type[BaseModule]]:
        with self._guard:
            if self._loaded is None:
                self._loaded = dict(load_modules(self._entries, log).loaded)
            return self._loaded

    # -- base de contrôle -----------------------------------------------------------------------
    def _companies(self, only: Sequence[str] | None) -> list[_Company]:
        stmt = select(Entreprise).order_by(Entreprise.slug)
        if only:
            stmt = stmt.where(Entreprise.slug.in_(list(only)))
        with Session(self._control) as db:
            return [self._snapshot(e) for e in db.scalars(stmt)]

    def _company(self, entreprise_id: str) -> _Company:
        with Session(self._control) as db:
            row = db.get(Entreprise, entreprise_id)
            if row is None:
                raise MigratorError("Entreprise introuvable.", code="company_not_found")
            return self._snapshot(row)

    @staticmethod
    def _snapshot(row: Entreprise) -> _Company:
        return _Company(
            row.id, row.slug, row.statut, row.etat_provisionnement, row.nom_base,
            row.identifiants_chiffres, tuple(row.modules_actifs or ()), row.maintenance,
        )  # fmt: skip

    def _start(self, execution_id: str, entreprise_id: str, module: str, before: int | None) -> str:
        row = MigrationEntreprise(
            id=str(uuid.uuid4()), execution_id=execution_id, entreprise_id=entreprise_id,
            module=module, version_avant=before, statut="en_cours", debut_le=self._clock(),
        )  # fmt: skip
        row_id = row.id
        with Session(self._control) as db:
            db.add(row)
            db.commit()
        return row_id

    def _finish(self, row_id: str, statut: str, after: int | None, error: str) -> None:
        with Session(self._control) as db:
            db.execute(
                update(MigrationEntreprise)
                .where(MigrationEntreprise.id == row_id)
                .values(statut=statut, version_apres=after, erreur=error or None, fin_le=self._clock())
            )
            db.commit()

    def _record(
        self, execution_id: str, entreprise_id: str, result: ModuleResult, statut: str, error: str
    ) -> None:
        row_id = self._start(execution_id, entreprise_id, result.module, result.version_avant)
        self._finish(row_id, statut, result.version_apres, error)

    def _close_interrupted(self, entreprise_id: str) -> None:
        """Sous le verrou, une ligne « en_cours » ne peut venir que d'une exécution interrompue."""
        with Session(self._control) as db:
            db.execute(
                update(MigrationEntreprise)
                .where(
                    MigrationEntreprise.entreprise_id == entreprise_id,
                    MigrationEntreprise.statut == "en_cours",
                )
                .values(statut="echouee", erreur="exécution interrompue", fin_le=self._clock())
            )
            db.commit()

    def _status_of(self, company: _Company) -> TenantStatus:
        with Session(self._control) as db:
            latest = db.scalar(
                select(MigrationEntreprise.execution_id)
                .where(MigrationEntreprise.entreprise_id == company.entreprise_id)
                .order_by(MigrationEntreprise.debut_le.desc())
                .limit(1)
            )
            last = {
                r.module: r.statut
                for r in db.scalars(
                    select(MigrationEntreprise)
                    .where(
                        MigrationEntreprise.entreprise_id == company.entreprise_id,
                        MigrationEntreprise.execution_id == latest,
                    )
                    .order_by(MigrationEntreprise.debut_le)
                )
            }
        versions: dict[str, int] = {}
        error = ""
        reason = self._ignore_reason(company)
        if reason is not None:
            error = reason
        else:
            assert company.nom_base and company.token
            password = ""
            engine: Engine | None = None
            try:
                password = self._box.decrypt_text(company.token, credentials_context(company.entreprise_id))
                engine = self._strategy.connect(company.nom_base, password)
                versions = read_versions(engine)
            except Exception as exc:
                error = "base illisible : " + self._clean(exc, password)
            finally:
                if engine is not None:
                    engine.dispose()
        return TenantStatus(
            company.slug, company.statut, company.etat, company.maintenance, versions,
            LATEST_TENANT_VERSION, last, error,
        )  # fmt: skip

    @staticmethod
    def _clean(exc: Exception, password: str = "") -> str:
        """Message sans secret ni données : SQLAlchemy joint la requête et ses paramètres, on coupe."""
        message = f"{type(exc).__name__}: {exc}".split("[SQL:")[0].split("[parameters:")[0]
        if password:
            message = message.replace(password, "***")
        return scrub(message.strip())


# -- ligne de commande -------------------------------------------------------------------------
def _url(value: str | None, variable: str) -> str:
    url = (value or os.environ.get(variable, "")).strip()
    if not url:
        raise MigratorError(f"{variable} est absente.", code="missing_setting")
    parsed = make_url(url)
    if parsed.drivername == "postgresql":
        parsed = parsed.set(drivername="postgresql+psycopg")
    return parsed.render_as_string(hide_password=False)


def _parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--control-url", help="défaut : VORPAL_CONTROL_DATABASE_URL")
    common.add_argument("--admin-url", help="défaut : VORPAL_ADMIN_DATABASE_URL")
    common.add_argument("--tenant", action="append", default=[], help="slug (répétable)")
    common.add_argument("--json", action="store_true")
    parser = argparse.ArgumentParser(prog="python -m vorpal.plateforme.tenancy.migrator")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("status", parents=[common], help="état de chaque entreprise, sans écriture")
    run = commands.add_parser("migrate-tenants", parents=[common], help="met les entreprises à jour")
    run.add_argument("--sauvegarde-confirmee", action="store_true", help="obligatoire")
    run.add_argument("--delai", type=float, default=DEFAULT_DRAIN_SECONDS, help="secondes d'attente")
    maintenance = commands.add_parser("maintenance", parents=[common], help="lever la maintenance")
    maintenance.add_argument("action", choices=["off"])
    return parser


def _check_arguments(args: argparse.Namespace) -> None:
    if args.command == "migrate-tenants" and not args.sauvegarde_confirmee:
        raise MigratorError(
            "Aucune sauvegarde automatique (G3 absente) : sauvegardez, puis ajoutez --sauvegarde-confirmee.",
            code="backup_unconfirmed",
        )
    if args.command == "maintenance" and len(args.tenant) != 1:
        raise MigratorError("Indiquez exactement un --tenant.", code="tenant_required")


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    control: Engine | None = None
    try:
        _check_arguments(args)
        control = create_engine(_url(args.control_url, "VORPAL_CONTROL_DATABASE_URL"))
        migrator = TenantMigrator(
            control,
            PostgresDedicatedStrategy(_url(args.admin_url, "VORPAL_ADMIN_DATABASE_URL")),
            SecretBox(KeyRing.from_environment()),
            load_catalog(),
            drain_seconds=getattr(args, "delai", DEFAULT_DRAIN_SECONDS),
        )
        only = args.tenant or None
        if args.command == "maintenance":
            done = migrator.maintenance_off(args.tenant[0])
            print("maintenance levée" if done else "la maintenance n'était pas active")
            return 0
        if args.command == "status":
            states = migrator.status(only)
            if args.json:
                print(json.dumps([asdict(s) for s in states], ensure_ascii=False, indent=2))
            else:
                for state in states:
                    print(state.line())
            return 1 if any(s.erreur.startswith("base illisible") for s in states) else 0
        results = migrator.migrate(only)
        if args.json:
            print(json.dumps([asdict(r) for r in results], ensure_ascii=False, indent=2))
        else:
            for result in results:
                print(result.line())
        return exit_code(results)
    except Exception as exc:  # jamais de trace brute : elle pourrait contenir une URL avec mot de passe
        print(f"ERREUR : {scrub(str(exc))}", file=sys.stderr)
        return 2
    finally:
        if control is not None:
            control.dispose()


if __name__ == "__main__":
    sys.exit(main())
