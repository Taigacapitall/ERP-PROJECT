"""Contexte d'exécution par entreprise (brique C3, cahier v1.1 §5.1, §8.1 et règles R5, R6).

``TenantRuntime.acquire(entreprise_id)`` renvoie un **bail** sur le ``TenantContext`` de l'entreprise :
son moteur SQL (connecté EN TANT QUE son rôle PostgreSQL, pool 4+2 avec ``pool_pre_ping``), un
``AppContext`` complet (bus d'événements, autorisations et services propres), le registre de ses seuls
modules actifs, et l'audit et les événements **persistants** de G1 (``PersistentAuditLog``,
``SqlEventStore``) dans la base de l'entreprise. Rien n'est partagé entre deux entreprises : ni moteur,
ni bus, ni instance de module, ni journal.

    with runtime.acquire(entreprise_id) as tenant:      # entreprise_id vient de la SESSION (R5)
        tenant.app.audit.record(...)
        sales = tenant.module("ventes")

Cycle de vie (mécanique dans ``cache.py``) : cache LRU borné (``max_contexts``), expiration après
inactivité, compteur d'usage (un contexte utilisé n'est jamais fermé, seulement retiré puis fermé au
dernier bail rendu), une seule instance vivante par entreprise (le rôle est limité à 4+2 connexions),
``dispose()`` systématique du moteur et arrêt des modules à chaque fermeture, arrêt propre
(``close``). Le plafond global de connexions est vérifié à la construction des réglages :
``max_contexts x (pool + débordement) <= max_total_connections``.

Sécurité : le mot de passe du rôle est relu de la base de contrôle (B2, contexte
``entreprise:<id>:base``) au moment de l'ouverture, n'est jamais conservé dans le contexte et est
masqué des messages d'erreur. Une entreprise qui n'est pas ``active`` et entièrement provisionnée
n'est jamais ouverte ; l'état est revérifié périodiquement sur un contexte déjà ouvert
(``status_check_interval``) : une suspension (C6/C7) prend effet sans redémarrage. Après un changement
d'identifiants ou de modules, appeler ``invalidate``.

Un module qui ne démarre pas (absent, archivé, constructeur à arguments sans fabrique, dépendance
manquante, échec de ``start``) ne bloque jamais l'entreprise : il est signalé dans
``TenantContext.skipped`` / ``module_states`` et ``module(nom)`` le refuse (C1).
"""

from __future__ import annotations

import logging
import os
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from types import MappingProxyType, TracebackType
from typing import Self

from sqlalchemy import select, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

from vorpal.core.config import AppConfig
from vorpal.core.context import AppContext
from vorpal.core.errors import NotFoundError, ValidationError, VorpalError
from vorpal.core.events import EventBus
from vorpal.core.module import BaseModule
from vorpal.core.registry import ModuleRegistry
from vorpal.core.security import AuthorizationService
from vorpal.core.services import ServiceRegistry
from vorpal.plateforme.audit.event_store import SqlEventStore
from vorpal.plateforme.audit.persistent_audit import PersistentAuditLog
from vorpal.plateforme.audit.schema import LATEST_TENANT_VERSION, MODULE_NAME
from vorpal.plateforme.catalog import CatalogEntry, load_modules
from vorpal.plateforme.control.models import Entreprise
from vorpal.plateforme.security.secrets import SecretBox, SecretError
from vorpal.plateforme.tenancy.cache import CacheStats, Lease, LeasedCache
from vorpal.plateforme.tenancy.provisioner import ModuleFactory, default_module_factory
from vorpal.plateforme.tenancy.strategy import PoolSettings, TenantStrategy


def _schema_version(engine: Engine) -> int:
    """Version du schéma Plateforme de la base, en LECTURE SEULE (0 si la table de versions est absente)."""
    try:
        with engine.connect() as conn:
            row = conn.execute(
                text("SELECT version FROM vorpal_schema_versions WHERE module_name = :name"),
                {"name": MODULE_NAME},
            ).first()
    except SQLAlchemyError:
        return 0
    return int(row[0]) if row is not None else 0


class TenantRuntimeError(VorpalError):
    """Erreur du contexte d'exécution des entreprises."""


class TenantUnavailableError(TenantRuntimeError):
    """L'entreprise existe mais ne peut pas être servie (le code dit pourquoi).

    Codes : ``company_suspended``, ``company_archived``, ``company_not_active``,
    ``company_not_provisioned``, ``tenant_credentials_unreadable``, ``tenant_unreachable``,
    ``tenant_schema_missing``.
    """


def credentials_context(entreprise_id: str) -> str:
    """Contexte authentifié du mot de passe du rôle (identique à celui du provisionnement C2)."""
    return f"entreprise:{entreprise_id}:base"


def _utc_now() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True)
class RuntimeSettings:
    """Réglages du contexte d'exécution. Valeurs à relire après la mesure de mémoire (brique G6)."""

    pool: PoolSettings = field(default_factory=PoolSettings)
    max_contexts: int = 6  # entreprises ouvertes en même temps
    max_total_connections: int = 40  # plafond global (``max_connections`` de PostgreSQL, avec marge)
    idle_ttl: timedelta = timedelta(minutes=15)  # inactivité avant fermeture d'un contexte libre
    acquire_timeout: float = 30.0  # secondes d'attente d'une place ou d'une construction
    status_check_interval: timedelta = timedelta(seconds=30)  # revérification du statut (0 = toujours)
    close_wait: float = 10.0  # secondes accordées aux requêtes en cours lors de l'arrêt

    def __post_init__(self) -> None:
        if self.max_contexts < 1 or self.max_total_connections < 1:
            raise ValidationError("Réglages invalides : valeurs strictement positives attendues.")
        if self.idle_ttl <= timedelta(0) or self.status_check_interval < timedelta(0):
            raise ValidationError("Réglages invalides : durées incohérentes.")
        if self.acquire_timeout < 0 or self.close_wait < 0:
            raise ValidationError("Réglages invalides : délais négatifs.")
        worst_case = self.max_contexts * self.pool.max_connections
        if worst_case > self.max_total_connections:
            raise ValidationError(
                f"{self.max_contexts} contextes x {self.pool.max_connections} connexions = "
                f"{worst_case}, au-delà du plafond de {self.max_total_connections} connexions.",
                code="connection_ceiling",
            )

    @property
    def connection_bound(self) -> int:
        """Nombre maximal de connexions que le contexte d'exécution peut tenir ouvertes."""
        return self.max_contexts * self.pool.max_connections

    @classmethod
    def from_environ(cls, env: Mapping[str, str] | None = None) -> RuntimeSettings:
        """Réglages par défaut, surchargés par l'environnement : ``VORPAL_TENANT_POOL_SIZE``,
        ``VORPAL_TENANT_MAX_OVERFLOW``, ``VORPAL_TENANT_MAX_CONTEXTS``,
        ``VORPAL_TENANT_MAX_CONNECTIONS`` et ``VORPAL_TENANT_IDLE_SECONDS``."""
        source = os.environ if env is None else env

        def number(name: str, default: int) -> int:
            raw = source.get(name, "").strip()
            if not raw:
                return default
            try:
                return int(raw)
            except ValueError as exc:
                raise ValidationError(f"{name} doit être un entier.", code="invalid_setting") from exc

        base = cls()
        return cls(
            pool=PoolSettings(
                pool_size=number("VORPAL_TENANT_POOL_SIZE", base.pool.pool_size),
                max_overflow=number("VORPAL_TENANT_MAX_OVERFLOW", base.pool.max_overflow),
            ),
            max_contexts=number("VORPAL_TENANT_MAX_CONTEXTS", base.max_contexts),
            max_total_connections=number(
                "VORPAL_TENANT_MAX_CONNECTIONS", base.max_total_connections
            ),
            idle_ttl=timedelta(
                seconds=number("VORPAL_TENANT_IDLE_SECONDS", int(base.idle_ttl.total_seconds()))
            ),
        )


@dataclass(frozen=True, eq=False, repr=False)
class TenantContext:
    """Tout ce qui sert une entreprise. Valide uniquement tant que le bail est détenu."""

    entreprise_id: str
    slug: str
    nom_base: str
    app: AppContext
    registry: ModuleRegistry
    audit: PersistentAuditLog
    events: SqlEventStore
    modules: Mapping[str, BaseModule]  # modules instanciés pour cette entreprise
    module_states: Mapping[str, str]  # état de chacun (RUNNING, FAILED...)
    skipped: Mapping[str, str]  # activés mais écartés, avec la raison
    opened_at: datetime

    def __repr__(self) -> str:  # court, sans moteur ni identifiants
        return f"TenantContext(slug={self.slug!r}, modules={sorted(self.module_states.items())})"

    @property
    def engine(self) -> Engine:
        return self.app.db

    def module(self, name: str) -> BaseModule:
        """Le module s'il tourne pour cette entreprise ; sinon ``NotFoundError`` (``module_unavailable``)."""
        instance = self.modules.get(name)
        if instance is None or self.module_states.get(name) != "RUNNING":
            reason = self.skipped.get(name) or self.module_states.get(name) or "non activé"
            raise NotFoundError(
                f"Module indisponible pour cette entreprise : {name} ({reason}).",
                code="module_unavailable",
            )
        return instance


TenantLease = Lease[TenantContext]


@dataclass(frozen=True)
class _Company:
    entreprise_id: str
    slug: str
    nom_base: str
    token: str = field(repr=False)
    modules: tuple[str, ...] = ()


def _check_servable(statut: str, etat: str) -> None:
    if statut == "suspendue":
        raise TenantUnavailableError("Entreprise suspendue.", code="company_suspended")
    if statut == "archivee":
        raise TenantUnavailableError("Entreprise archivée.", code="company_archived")
    if statut != "active":
        raise TenantUnavailableError("Entreprise non active.", code="company_not_active")
    if etat != "termine":
        raise TenantUnavailableError(
            "Provisionnement de l'entreprise inachevé.", code="company_not_provisioned"
        )


class TenantRuntime:
    def __init__(
        self,
        control_engine: Engine,
        strategy: TenantStrategy,
        secret_box: SecretBox,
        entries: list[CatalogEntry],
        *,
        settings: RuntimeSettings | None = None,
        module_factory: ModuleFactory = default_module_factory,
        base_config: AppConfig | None = None,
        clock: Callable[[], datetime] = _utc_now,
        logger: logging.Logger | None = None,
        bus_listeners: Sequence[Callable[[str, EventBus], None]] = (),
    ) -> None:
        self._bus_listeners = tuple(bus_listeners)
        self._control = control_engine
        self._strategy = strategy
        self._box = secret_box
        self._entries = entries
        self._by_name = {e.name: e for e in entries}
        self._settings = settings or RuntimeSettings()
        self._factory = module_factory
        self._base_config = base_config or AppConfig()
        self._clock = clock
        self._log = logger or logging.getLogger("vorpal.plateforme.tenancy")
        self._loaded: dict[str, type[BaseModule]] | None = None
        self._loaded_lock = threading.Lock()
        self._cache: LeasedCache[TenantContext] = LeasedCache(
            build=self._build,
            close=self._close_context,
            max_entries=self._settings.max_contexts,
            idle_ttl=self._settings.idle_ttl,
            acquire_timeout=self._settings.acquire_timeout,
            validate=self._revalidate,
            validate_every=self._settings.status_check_interval,
            clock=clock,
            logger=self._log,
        )

    # -- API publique ---------------------------------------------------------------------------
    @property
    def settings(self) -> RuntimeSettings:
        return self._settings

    def acquire(self, entreprise_id: str) -> TenantLease:
        """Bail sur le contexte de l'entreprise (à rendre : ``with`` ou ``release``).

        ``entreprise_id`` doit venir de la session authentifiée, jamais du client (R5).
        Lève ``NotFoundError`` (entreprise inconnue), ``TenantUnavailableError`` (suspendue, non
        provisionnée, base injoignable...), ``CacheSaturatedError`` (aucune place libre dans le délai)
        ou ``CacheClosedError`` (arrêt en cours).
        """
        if not entreprise_id or not entreprise_id.strip():
            raise ValidationError("Identifiant d'entreprise obligatoire.", code="invalid_company")
        return self._cache.acquire(entreprise_id)

    def invalidate(self, entreprise_id: str) -> None:
        """Retire le contexte (suspension, changement d'identifiants ou de modules) : fermé tout de
        suite s'il est libre, sinon au dernier bail rendu. Le prochain ``acquire`` en reconstruit un."""
        self._cache.invalidate(entreprise_id)

    def reap_idle(self) -> int:
        """Ferme les contextes libres inactifs (appelé aussi à chaque ``acquire``) ; renvoie leur nombre."""
        return self._cache.reap()

    def stats(self) -> CacheStats:
        return self._cache.stats()

    def open_ids(self) -> list[str]:
        """Entreprises dont un contexte est ouvert ou en cours d'ouverture/fermeture (ordre LRU)."""
        return self._cache.keys()

    def close(self) -> None:
        """Arrêt propre : refuse les nouvelles demandes, laisse ``close_wait`` secondes aux requêtes en
        cours, arrête les modules et libère chaque moteur. Idempotent."""
        self._cache.close(wait=self._settings.close_wait)

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()

    # -- construction d'un contexte ---------------------------------------------------------------
    def _load_company(self, entreprise_id: str) -> _Company:
        stmt = select(
            Entreprise.slug,
            Entreprise.nom_base,
            Entreprise.statut,
            Entreprise.etat_provisionnement,
            Entreprise.identifiants_chiffres,
            Entreprise.modules_actifs,
        ).where(Entreprise.id == entreprise_id)
        with self._control.connect() as conn:
            row = conn.execute(stmt).one_or_none()
        if row is None:
            raise NotFoundError("Entreprise introuvable.", code="company_not_found")
        _check_servable(row.statut, row.etat_provisionnement)
        if not row.nom_base or not row.identifiants_chiffres:
            raise TenantUnavailableError(
                "Provisionnement de l'entreprise inachevé.", code="company_not_provisioned"
            )
        return _Company(
            entreprise_id=entreprise_id,
            slug=row.slug,
            nom_base=row.nom_base,
            token=row.identifiants_chiffres,
            modules=tuple(row.modules_actifs or ()),
        )

    def _revalidate(self, entreprise_id: str, _context: TenantContext) -> None:
        """Contrôle périodique d'un contexte déjà ouvert : l'entreprise est-elle toujours servable ?"""
        stmt = select(Entreprise.statut, Entreprise.etat_provisionnement).where(
            Entreprise.id == entreprise_id
        )
        with self._control.connect() as conn:
            row = conn.execute(stmt).one_or_none()
        if row is None:
            raise NotFoundError("Entreprise introuvable.", code="company_not_found")
        _check_servable(row.statut, row.etat_provisionnement)

    def _build(self, entreprise_id: str) -> TenantContext:
        company = self._load_company(entreprise_id)
        try:
            password = self._box.decrypt_text(company.token, credentials_context(entreprise_id))
        except SecretError as exc:
            raise TenantUnavailableError(
                "Identifiants de l'entreprise illisibles.", code="tenant_credentials_unreadable"
            ) from exc
        try:
            engine = self._strategy.open_pooled(company.nom_base, password, self._settings.pool)
        except VorpalError:
            raise
        except Exception as exc:
            raise self._unreachable(company, exc, password) from exc
        registry: ModuleRegistry | None = None
        try:
            self._check_schema(engine)
            audit = PersistentAuditLog(engine)
            events = SqlEventStore(engine)
            app = self._app_context(engine, audit, events)
            for listen in self._bus_listeners:  # F1 : avant le démarrage des modules
                listen(company.entreprise_id, app.event_bus)
            registry, instances, skipped = self._start_modules(app, company.modules)
            return TenantContext(
                entreprise_id=company.entreprise_id,
                slug=company.slug,
                nom_base=company.nom_base,
                app=app,
                registry=registry,
                audit=audit,
                events=events,
                modules=MappingProxyType(dict(instances)),
                module_states=MappingProxyType(
                    {name: registry.get_state(name).value for name in instances}
                ),
                skipped=MappingProxyType(dict(skipped)),
                opened_at=self._clock(),
            )
        except BaseException as exc:
            self._abort(registry, engine)  # jamais de connexion ni de module laissés derrière
            if isinstance(exc, VorpalError) or not isinstance(exc, Exception):
                raise
            raise self._unreachable(company, exc, password) from exc

    def _unreachable(self, company: _Company, exc: Exception, password: str) -> TenantUnavailableError:
        detail = f"{type(exc).__name__} : {exc}".replace(password, "***")
        self._log.warning("Entreprise %s : ouverture impossible (%s).", company.slug, detail)
        return TenantUnavailableError(
            "Base de l'entreprise inaccessible.", code="tenant_unreachable"
        )

    def _check_schema(self, engine: Engine) -> None:
        with engine.connect() as conn:  # connexion, authentification, base : échec = « injoignable »
            conn.execute(text("SELECT 1"))
        try:
            PersistentAuditLog(engine).count()
        except SQLAlchemyError as exc:
            raise TenantUnavailableError(
                "Schéma Plateforme absent de la base de l'entreprise (provisionnement ou migration "
                "à refaire).",
                code="tenant_schema_missing",
            ) from exc
        # D7 : jamais de migration implicite à l'ouverture. Une base en retard est refusée avec une
        # erreur explicite ; l'exploitation lance scripts/d7_migrate_tenants.py.
        version = _schema_version(engine)
        if version < LATEST_TENANT_VERSION:
            raise TenantUnavailableError(
                f"Schéma Plateforme de l'entreprise en version {version}, version {LATEST_TENANT_VERSION} "
                "exigée : exécuter scripts/d7_migrate_tenants.py.",
                code="tenant_schema_outdated",
            )

    def _app_context(
        self, engine: Engine, audit: PersistentAuditLog, events: SqlEventStore
    ) -> AppContext:
        config = self._base_config.model_copy(
            update={"db_url": engine.url.render_as_string(hide_password=True)}
        )
        return AppContext(
            event_bus=EventBus(store=events),
            services=ServiceRegistry(),
            config=config,
            db=engine,
            audit=audit,
            authz=AuthorizationService(),
            clock=self._clock,
        )

    # -- modules --------------------------------------------------------------------------------
    def _load(self) -> dict[str, type[BaseModule]]:
        with self._loaded_lock:
            if self._loaded is None:
                self._loaded = dict(load_modules(self._entries, self._log).loaded)
            return self._loaded

    def _start_modules(
        self, app: AppContext, wanted: Sequence[str]
    ) -> tuple[ModuleRegistry, dict[str, BaseModule], dict[str, str]]:
        loaded = self._load()
        instances: dict[str, BaseModule] = {}
        skipped: dict[str, str] = {}
        for name in wanted:
            entry = self._by_name.get(name)
            if entry is None:
                skipped[name] = "absent du catalogue"
            elif entry.is_archived:
                skipped[name] = "archivé"
            elif name not in loaded:
                skipped[name] = "indisponible (import impossible)"
            else:
                try:
                    module = self._factory(entry, loaded[name])
                except Exception as exc:
                    self._log.warning("Module %s non instancié : %s", name, exc)
                    skipped[name] = "instanciation impossible (fabrique requise ?)"
                    continue
                if module.manifest.name != name:
                    skipped[name] = "manifeste incohérent avec le catalogue"
                else:
                    instances[name] = module
        changed = True
        while changed:  # un module dont une dépendance manque ne démarre pas
            changed = False
            for name in list(instances):
                depends = {*self._by_name[name].depends, *instances[name].manifest.depends}
                missing = sorted(d for d in depends if d not in instances)
                if missing:
                    skipped[name] = f"dépendance indisponible : {', '.join(missing)}"
                    del instances[name]
                    changed = True
        registry = ModuleRegistry(self._log)
        for module in instances.values():
            registry.register(module)
        registry.start_all(app)  # un module qui échoue passe FAILED sans bloquer les autres
        for name, module in instances.items():
            hook = getattr(module, "on_activation", None)  # données de départ, idempotent
            if hook is None or registry.get_state(name).name != "RUNNING":
                continue
            try:
                hook()
            except Exception as exc:
                self._log.warning("Module %s : données de départ non créées : %s", name, exc)
        return registry, instances, skipped

    # -- fermeture ------------------------------------------------------------------------------
    @staticmethod
    def _abort(registry: ModuleRegistry | None, engine: Engine) -> None:
        try:
            if registry is not None:
                registry.stop_all()
        finally:
            engine.dispose()

    def _close_context(self, context: TenantContext) -> None:
        try:
            context.registry.stop_all()
        except Exception:
            self._log.exception("Arrêt des modules de %s en erreur.", context.slug)
        finally:
            context.engine.dispose()  # toujours : aucune connexion ne reste ouverte
