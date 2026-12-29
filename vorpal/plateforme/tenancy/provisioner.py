"""Provisionnement d'une entreprise (brique C2, cahier §5.1 et §8.1).

Étapes, chacune idempotente (on peut donc toujours relancer ``provision`` après un échec) :

1. ``reserve``      : nom de base, mot de passe du rôle (chiffré par B2 AVANT toute création) et
                      modules activés, enregistrés dans la base de contrôle ;
2. ``role``         : rôle PostgreSQL dédié (``TenantStrategy.ensure_role``) ;
3. ``base``         : base dédiée dont ce rôle est propriétaire (``ensure_database``) ;
4. ``schema``       : migrations ``plateforme`` (G1) puis modules activés, exécutées connecté EN TANT
                      QUE rôle de l'entreprise (il possède donc ses tables) ;
5. ``finalisation`` : UNE transaction de contrôle : rôles par défaut, administrateur initial (mot de
                      passe temporaire), appartenance propriétaire, statut ``active``.

Chaque étape validée fait l'objet d'un commit distinct dans la base de contrôle ; aucune transaction
de contrôle n'est ouverte autour de ``CREATE DATABASE``. Un échec laisse ``etat_provisionnement`` à
``echec`` et ``derniere_erreur`` renseignée (sans secret) : rappeler ``provision`` reprend sans doublon.

Exclusion mutuelle : un verrou portable (colonne ``provisionnement_verrou_le``, pris par un UPDATE
conditionnel, expirant après ``LOCK_TTL``) interdit deux provisionnements simultanés de la même
entreprise, sur PostgreSQL comme sur SQLite, et survit à un arrêt brutal sans rester bloqué.

Le mot de passe temporaire de l'administrateur n'est renvoyé qu'une fois, dans ``ProvisionResult`` ;
la finalisation étant atomique, il n'est jamais perdu par un échec antérieur. S'il est perdu côté
appelant, l'administrateur Vorpal le régénère (``reset_password``, B3).
"""

from __future__ import annotations

import inspect
import logging
import os
import re
import secrets as pysecrets
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, cast

from sqlalchemy import or_, select, update
from sqlalchemy.engine import CursorResult, Engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from vorpal.core.audit import AuditLog
from vorpal.core.config import AppConfig
from vorpal.core.context import AppContext
from vorpal.core.errors import ConflictError, NotFoundError, ValidationError, VorpalError
from vorpal.core.events import EventBus, InMemoryEventStore
from vorpal.core.module import BaseModule
from vorpal.core.security import AuthorizationService
from vorpal.core.services import ServiceRegistry
from vorpal.plateforme.audit.changes import install_change_tracking
from vorpal.plateforme.audit.schema import apply_schema
from vorpal.plateforme.catalog import CatalogEntry, load_modules
from vorpal.plateforme.control.models import Appartenance, Entreprise, Utilisateur
from vorpal.plateforme.control.users import create_user_with_temporary_password, normalize_email
from vorpal.plateforme.security import support
from vorpal.plateforme.security.passwords import PasswordService
from vorpal.plateforme.security.rbac import (
    OWNER_CODE,
    RoleDefinition,
    install_default_roles,
    known_permissions,
    load_default_roles,
)
from vorpal.plateforme.security.secrets import SecretBox
from vorpal.plateforme.tenancy.strategy import TenantStrategy
from vorpal.plateforme.tenancy.subscription_apply import ensure_subscription

LOCK_TTL = timedelta(minutes=15)
DATABASE_PREFIX = "vorpal_"
# « vorpal_ » + slug doit tenir dans 63 caractères (limite PostgreSQL).
SLUG_PATTERN = re.compile(r"^[a-z][a-z0-9_]{0,55}$")
STEPS = ("reserve", "role", "base", "schema", "finalisation")

StepHook = Callable[[str], None]
ModuleFactory = Callable[[CatalogEntry, type[BaseModule]], BaseModule]


class ProvisioningError(VorpalError):
    """Le provisionnement a échoué (relancer ``provision`` pour reprendre)."""


class ProvisioningInProgressError(ProvisioningError):
    """Un autre provisionnement de la même entreprise est en cours."""


SUPPORT_OPERATOR_VARIABLE = "VORPAL_SUPPORT_OPERATOR"

@dataclass(frozen=True)
class ProvisionResult:
    entreprise_id: str
    nom_base: str
    modules: tuple[str, ...]
    admin_email: str
    # Renvoyé UNE fois, à la création du compte ; None si le compte existait déjà ou si l'entreprise
    # était déjà provisionnée.
    admin_temporary_password: str | None = field(default=None, repr=False)
    deja_provisionnee: bool = False


@dataclass
class _Run:
    entreprise_id: str
    admin_email: str
    admin_nom: str
    requested: Sequence[str] | None
    nom_base: str = ""
    password: str = field(default="", repr=False)
    modules: tuple[str, ...] = ()
    admin_password: str | None = field(default=None, repr=False)


def default_module_factory(entry: CatalogEntry, cls: type[BaseModule]) -> BaseModule:
    """Instancie le module sans argument ; les modules à arguments (DGI) exigent une fabrique."""
    try:
        return cls()
    except TypeError as exc:
        raise ProvisioningError(
            f"Le module {entry.name} exige des arguments : fournir une module_factory.",
            code="module_factory_required",
        ) from exc


def _instantiable(cls: type[BaseModule]) -> bool:
    for p in inspect.signature(cls).parameters.values():
        required = p.default is inspect.Parameter.empty and p.kind in (
            inspect.Parameter.POSITIONAL_ONLY,
            inspect.Parameter.POSITIONAL_OR_KEYWORD,
            inspect.Parameter.KEYWORD_ONLY,
        )
        if required:
            return False
    return True


def _utc_now() -> datetime:
    return datetime.now(UTC)


def validate_slug(slug: str) -> str:
    if not SLUG_PATTERN.fullmatch(slug):
        raise ValidationError(
            "Identifiant d'entreprise invalide : minuscules, chiffres et _ ; 56 caractères au plus.",
            code="invalid_slug",
        )
    return slug


class TenantProvisioner:
    def __init__(
        self,
        control_engine: Engine,
        strategy: TenantStrategy,
        secret_box: SecretBox,
        password_service: PasswordService,
        entries: list[CatalogEntry],
        *,
        roles: list[RoleDefinition] | None = None,
        module_factory: ModuleFactory = default_module_factory,
        clock: Callable[[], datetime] = _utc_now,
        step_hook: StepHook | None = None,
        logger: logging.Logger | None = None,
        support_operator: str | None = None,
    ) -> None:
        self._control = control_engine
        # C5 : bénéficiaire de l'octroi d'ouverture (vide ou absent : aucun octroi).
        self._support_operator = (
            support_operator
            if support_operator is not None
            else os.environ.get(SUPPORT_OPERATOR_VARIABLE, "")
        ).strip()
        self._strategy = strategy
        self._box = secret_box
        self._hasher = password_service
        self._entries = entries
        self._by_name = {e.name: e for e in entries}
        self._roles = roles if roles is not None else load_default_roles(known_permissions(entries))
        self._factory = module_factory
        self._clock = clock
        self._hook = step_hook
        self._log = logger or logging.getLogger("vorpal.plateforme.tenancy")
        self._loaded: dict[str, type[BaseModule]] | None = None

    # -- API publique ---------------------------------------------------------------------------
    def register(self, slug: str, nom: str) -> str:
        """Crée l'entreprise « en attente de validation » (sans base) et renvoie son identifiant.

        Idempotent sur le slug : si l'entreprise existe déjà, son identifiant est renvoyé.
        """
        slug = validate_slug(slug)
        nom = nom.strip()
        if not nom:
            raise ValidationError("Le nom de l'entreprise est obligatoire.", code="invalid_name")
        with Session(self._control) as session:
            existing = session.scalar(select(Entreprise.id).where(Entreprise.slug == slug))
            if existing is not None:
                return existing
            company = Entreprise(slug=slug, nom=nom)
            session.add(company)
            try:
                session.commit()
            except IntegrityError as exc:  # course : créée entre-temps
                session.rollback()
                found = session.scalar(select(Entreprise.id).where(Entreprise.slug == slug))
                if found is None:
                    raise ConflictError("Création d'entreprise en conflit.") from exc
                return found
            return company.id

    def provision_new(
        self,
        slug: str,
        nom: str,
        *,
        admin_email: str,
        admin_nom: str,
        modules: Sequence[str] | None = None,
    ) -> ProvisionResult:
        """``register`` puis ``provision`` : le geste de l'administrateur Vorpal."""
        entreprise_id = self.register(slug, nom)
        return self.provision(
            entreprise_id, admin_email=admin_email, admin_nom=admin_nom, modules=modules
        )

    def provision(
        self,
        entreprise_id: str,
        *,
        admin_email: str,
        admin_nom: str,
        modules: Sequence[str] | None = None,
    ) -> ProvisionResult:
        email = normalize_email(admin_email)
        if not admin_nom.strip():
            raise ValidationError("Le nom de l'administrateur est obligatoire.", code="invalid_name")
        if not self._acquire(entreprise_id):
            raise ProvisioningInProgressError(
                "Un provisionnement de cette entreprise est déjà en cours.", code="in_progress"
            )
        run = _Run(entreprise_id, email, admin_nom.strip(), modules)
        step = "reserve"
        try:
            done = self._already_done(run)
            if done is not None:
                return done
            plan: list[tuple[str, Callable[[_Run], None], str | None]] = [
                ("reserve", self._step_reserve, None),
                ("role", self._step_role, "role_cree"),
                ("base", self._step_base, "base_creee"),
                ("schema", self._step_schema, "schema_applique"),
                ("finalisation", self._step_finalize, None),
            ]
            for step, action, etat in plan:
                if self._hook is not None:
                    self._hook(step)
                action(run)
                if etat is not None:
                    self._set_state(entreprise_id, etat)
                self._log.info("provisionnement %s : étape %s terminée", entreprise_id, step)
        except Exception as exc:
            if (
                step == "reserve"
                and isinstance(exc, VorpalError)
                and not isinstance(exc, ProvisioningError)
            ):
                raise  # erreur de saisie (slug, modules, nom pris) : rien à reprendre
            self._record_failure(entreprise_id, step, exc, run.password)
            raise ProvisioningError(
                f"Échec du provisionnement à l'étape « {step} ». Relancer pour reprendre.",
                code="provisioning_failed",
            ) from exc
        else:
            return ProvisionResult(
                entreprise_id=entreprise_id,
                nom_base=run.nom_base,
                modules=run.modules,
                admin_email=run.admin_email,
                admin_temporary_password=run.admin_password,
            )
        finally:
            self._release(entreprise_id)

    # -- verrou et état -------------------------------------------------------------------------
    def _acquire(self, entreprise_id: str) -> bool:
        now = self._clock()
        with Session(self._control) as session:
            result = cast(
                "CursorResult[Any]",
                session.execute(
                    update(Entreprise)
                    .where(
                        Entreprise.id == entreprise_id,
                        or_(
                            Entreprise.provisionnement_verrou_le.is_(None),
                            Entreprise.provisionnement_verrou_le < now - LOCK_TTL,
                        ),
                    )
                    .values(provisionnement_verrou_le=now)
                ),
            )
            session.commit()
            if result.rowcount == 1:
                return True
            if session.get(Entreprise, entreprise_id) is None:
                raise NotFoundError("Entreprise introuvable.", code="company_not_found")
            return False

    def _release(self, entreprise_id: str) -> None:
        try:
            with Session(self._control) as session:
                session.execute(
                    update(Entreprise)
                    .where(Entreprise.id == entreprise_id)
                    .values(provisionnement_verrou_le=None)
                )
                session.commit()
        except Exception:
            self._log.exception("verrou de provisionnement non libéré (%s)", entreprise_id)

    def _set_state(self, entreprise_id: str, etat: str) -> None:
        with Session(self._control) as session:
            session.execute(
                update(Entreprise)
                .where(Entreprise.id == entreprise_id)
                .values(etat_provisionnement=etat, derniere_erreur=None)
            )
            session.commit()

    def _record_failure(self, entreprise_id: str, step: str, exc: Exception, password: str) -> None:
        text = f"{step} : {type(exc).__name__} : {exc}"
        if password:
            text = text.replace(password, "***")
        try:
            with Session(self._control) as session:
                session.execute(
                    update(Entreprise)
                    .where(Entreprise.id == entreprise_id)
                    .values(etat_provisionnement="echec", derniere_erreur=text[:500])
                )
                session.commit()
        except Exception:
            self._log.exception("échec non enregistré (%s, étape %s)", entreprise_id, step)

    def _already_done(self, run: _Run) -> ProvisionResult | None:
        with Session(self._control) as session:
            company = session.get(Entreprise, run.entreprise_id)
            if company is None:
                raise NotFoundError("Entreprise introuvable.", code="company_not_found")
            if company.statut in ("suspendue", "archivee"):
                raise ValidationError(
                    "Une entreprise suspendue ou archivée ne se provisionne pas.",
                    code="company_not_provisionable",
                )
            if company.statut == "active" and company.etat_provisionnement == "termine":
                return ProvisionResult(
                    entreprise_id=company.id,
                    nom_base=company.nom_base or "",
                    modules=tuple(company.modules_actifs or ()),
                    admin_email=run.admin_email,
                    deja_provisionnee=True,
                )
        return None

    # -- étapes ---------------------------------------------------------------------------------
    def _context_label(self, entreprise_id: str) -> str:
        return f"entreprise:{entreprise_id}:base"

    def _step_reserve(self, run: _Run) -> None:
        with Session(self._control) as session:
            company = session.get(Entreprise, run.entreprise_id, with_for_update=True)
            if company is None:
                raise NotFoundError("Entreprise introuvable.", code="company_not_found")
            validate_slug(company.slug)
            company.nom_base = company.nom_base or f"{DATABASE_PREFIX}{company.slug}"
            selected = self._resolve_modules(company.modules_actifs, run.requested)
            company.modules_actifs = list(selected)
            label = self._context_label(company.id)
            if company.identifiants_chiffres is None:
                # Le mot de passe est stocké chiffré AVANT la création du rôle : une reprise le réutilise.
                company.identifiants_chiffres = self._box.encrypt(pysecrets.token_urlsafe(32), label)
            company.etat_provisionnement = "reserve"
            company.derniere_erreur = None
            try:
                session.commit()
            except IntegrityError as exc:
                session.rollback()
                raise ConflictError(
                    "Nom de base déjà réservé par une autre entreprise.", code="database_name_taken"
                ) from exc
            run.nom_base = company.nom_base
            run.password = self._box.decrypt_text(company.identifiants_chiffres, label)
            run.modules = selected

    def _step_role(self, run: _Run) -> None:
        self._strategy.ensure_role(run.nom_base, run.password)

    def _step_base(self, run: _Run) -> None:
        self._strategy.ensure_database(run.nom_base, run.nom_base)

    def _step_schema(self, run: _Run) -> None:
        loaded = self._load()
        engine = self._strategy.connect(run.nom_base, run.password)
        try:
            apply_schema(engine)
            ctx = self._context(engine)
            for name in run.modules:
                self._factory(self._by_name[name], loaded[name]).install(ctx)
            # D7 : pose du suivi des changements sur les tables des modules qui viennent d'être
            # installées (idempotent ; tables absentes ignorées).
            install_change_tracking(engine)
        finally:
            engine.dispose()

    def _step_finalize(self, run: _Run) -> None:
        with Session(self._control) as session:
            company = session.get(Entreprise, run.entreprise_id, with_for_update=True)
            if company is None:
                raise NotFoundError("Entreprise introuvable.", code="company_not_found")
            roles = install_default_roles(session, self._roles, company.id)
            owner = roles[OWNER_CODE]
            user = session.scalar(select(Utilisateur).where(Utilisateur.email == run.admin_email))
            temporary: str | None = None
            if user is None:
                user, temporary = create_user_with_temporary_password(
                    session, email=run.admin_email, nom=run.admin_nom, hasher=self._hasher
                )
            if user.operateur_vorpal:  # C5 : un opérateur n'est membre d'aucune entreprise
                raise ValidationError(
                    "Un compte opérateur Vorpal ne peut pas administrer une entreprise.",
                    code="operator_cannot_be_member",
                )
            member = session.scalar(
                select(Appartenance).where(
                    Appartenance.utilisateur_id == user.id,
                    Appartenance.entreprise_id == company.id,
                )
            )
            if member is None:
                session.add(
                    Appartenance(utilisateur_id=user.id, entreprise_id=company.id, role_id=owner.id)
                )
            company.statut = "active"
            company.etat_provisionnement = "termine"
            company.derniere_erreur = None
            company.modifie_le = self._clock()
            ensure_subscription(session, company.id, now=company.modifie_le)  # C7 : essai, dans la même transaction
            if self._support_operator:  # C5 : octroi d'ouverture, même transaction
                granted = support.grant_initial(
                    session, entreprise_id=company.id, owner_id=user.id,
                    operator_email=self._support_operator, now=company.modifie_le,
                )
                if granted is None:
                    logging.getLogger("vorpal.plateforme.support").warning(
                        "Aucun octroi de support initial posé pour l'entreprise %s "
                        "(opérateur inconnu, support coupé ou octroi déjà présent).",
                        company.id,
                    )
            if self._hook is not None:
                self._hook("finalisation:commit")  # tout ou rien : rien n'est encore validé
            session.commit()
            run.admin_password = temporary

    # -- modules --------------------------------------------------------------------------------
    def _load(self) -> dict[str, type[BaseModule]]:
        if self._loaded is None:
            self._loaded = dict(load_modules(self._entries, self._log).loaded)
        return self._loaded

    def _resolve_modules(
        self, stored: list[str] | None, requested: Sequence[str] | None
    ) -> tuple[str, ...]:
        loaded = self._load()
        if stored is not None:
            if requested is not None and sorted(requested) != sorted(stored):
                raise ValidationError(
                    "Les modules demandés diffèrent de ceux déjà réservés pour cette entreprise.",
                    code="modules_mismatch",
                )
            wanted = list(stored)
        elif requested is not None:
            wanted = list(requested)
        else:
            wanted = self._default_modules(loaded)
        if len(set(wanted)) != len(wanted):
            raise ValidationError("Module demandé en double.", code="invalid_modules")
        for name in wanted:
            entry = self._by_name.get(name)
            if entry is None or entry.is_archived or name not in loaded:
                raise ValidationError(
                    f"Module indisponible : {name}.", code="module_unavailable"
                )
            missing = [d for d in entry.depends if d not in wanted]
            if missing:
                raise ValidationError(
                    f"Le module {name} dépend de : {', '.join(missing)}.", code="module_dependency"
                )
        return self._ordered(wanted)

    def _default_modules(self, loaded: dict[str, type[BaseModule]]) -> list[str]:
        """Modules chargés, actifs et instanciables sans argument, dépendances comprises."""
        wanted = [
            e.name
            for e in self._entries
            if e.name in loaded and not e.is_archived and not e.manual_activation and _instantiable(loaded[e.name])
        ]
        changed = True
        while changed:
            changed = False
            for name in list(wanted):
                if any(d not in wanted for d in self._by_name[name].depends):
                    wanted.remove(name)
                    changed = True
        return wanted

    def _ordered(self, wanted: list[str]) -> tuple[str, ...]:
        """Ordre d'installation : les dépendances d'abord (ordre du catalogue sinon)."""
        remaining = [e.name for e in self._entries if e.name in wanted]
        ordered: list[str] = []
        while remaining:
            ready = [n for n in remaining if all(d in ordered for d in self._by_name[n].depends)]
            if not ready:
                raise ValidationError("Dépendance circulaire entre modules.", code="module_cycle")
            ordered.append(ready[0])
            remaining.remove(ready[0])
        return tuple(ordered)

    def _context(self, engine: Engine) -> AppContext:
        """Contexte minimal pour ``module.install`` : audit et bus en mémoire (C3 branchera G1)."""
        return AppContext(
            event_bus=EventBus(store=InMemoryEventStore()),
            services=ServiceRegistry(),
            config=AppConfig(db_url=engine.url.render_as_string(hide_password=True)),
            db=engine,
            audit=AuditLog(),
            authz=AuthorizationService(),
            clock=self._clock,
        )
