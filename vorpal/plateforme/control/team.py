"""Équipe et profil de l'entreprise (brique D6) : logique indépendante de tout framework web.

Comme ``users.py`` : les fonctions s'appuient sur une ``Session`` SQLAlchemy fournie par
l'appelant, font un ``flush`` et ne valident jamais la transaction (``commit`` à la charge de la
route). Chaque écriture ajoute sa ligne au ``journal_controle`` DANS LA MÊME transaction : le
changement et sa trace réussissent ou échouent ensemble.

Isolation : l'entreprise est TOUJOURS un paramètre fourni par l'appelant (celle de la session, R5) ;
toute requête sur les comptes passe par la jointure ``Appartenance.entreprise_id`` (la base de
contrôle est partagée et ``utilisateurs`` n'a pas de colonne d'entreprise).

Décisions appliquées (voir ADR-020) :

- « supprimer » = désactiver l'APPARTENANCE (jamais le compte global, jamais de suppression) ;
  les sessions de la personne dans cette entreprise sont révoquées, pas les autres ;
- le dernier propriétaire actif d'une entreprise ne peut être ni désactivé ni rétrogradé ; le
  verrou de l'entreprise (``lock_company``) rend l'invariant vrai sous concurrence ;
- seul un propriétaire attribue ou retire le rôle ``proprietaire`` ou modifie un propriétaire ;
  on n'attribue qu'un rôle dont toutes les permissions sont déjà détenues (pas d'élévation) ;
- un compte membre d'une autre entreprise n'est pas réinitialisable ici (``user_shared``) : le mot
  de passe est global, l'administrateur de A obtiendrait un accès à B ;
- les rôles attribuables sont ceux de l'entreprise (``roles.entreprise_id`` = la sienne).
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, cast

from sqlalchemy import func, select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from vorpal.core.errors import ConflictError, NotFoundError, ValidationError, VorpalError
from vorpal.plateforme.control.models import (
    Appareil,
    Appartenance,
    Entreprise,
    JournalControle,
    Role,
    Utilisateur,
)
from vorpal.plateforme.control.models import Session as SessionModel
from vorpal.plateforme.control.users import (
    DuplicateEmailError,
    UserNotFoundError,
    create_user_with_temporary_password,
    reset_password,
)
from vorpal.plateforme.security.passwords import PasswordService
from vorpal.plateforme.security.rbac import OWNER_CODE
from vorpal.plateforme.security.sessions import close_poste_sessions


# -- erreurs (codes stables ; la correspondance HTTP est dans api/errors.py ou héritée du Core) --
class TeamForbiddenError(VorpalError):
    """Refus de droit dans l'équipe (403) : rôle non attribuable, propriétaire protégé."""


class RoleForbiddenError(TeamForbiddenError):
    def __init__(self, message: str = "Ce rôle ne peut pas être attribué par vous.") -> None:
        super().__init__(message, code="role_forbidden")


class LastOwnerError(ConflictError):
    def __init__(self) -> None:
        super().__init__(
            "Le dernier propriétaire de l'entreprise ne peut être ni désactivé ni rétrogradé.",
            code="last_owner",
        )


class UserExistsError(ConflictError):
    def __init__(self) -> None:
        super().__init__("Cet identifiant n'est pas disponible.", code="user_exists")


class UserSharedError(ConflictError):
    def __init__(self) -> None:
        super().__init__(
            "Ce compte est aussi utilisé dans une autre entreprise : action impossible ici.",
            code="user_shared",
        )


class SelfChangeError(ConflictError):
    def __init__(self) -> None:
        super().__init__(
            "Vous ne pouvez pas appliquer cette action à votre propre compte.", code="self_change"
        )


class UserDisabledError(ConflictError):
    def __init__(self) -> None:
        super().__init__("Le compte de cet utilisateur est désactivé.", code="user_disabled")


class RoleNotFoundError(NotFoundError):
    def __init__(self) -> None:
        super().__init__("Rôle introuvable.", code="role_not_found")


class VersionConflictError(ConflictError):
    """La ressource a changé depuis la version attendue (If-Match) : 412 par ``api/errors.py``."""

    def __init__(self, current_version: int) -> None:
        super().__init__("La ressource a été modifiée entre-temps.", code="version_conflict")
        self.current_version = current_version


class CompanyNotFoundError(NotFoundError):
    def __init__(self) -> None:
        super().__init__("Entreprise introuvable.", code="company_not_found")


# -- acteur et résultats ----------------------------------------------------------------------
@dataclass(frozen=True)
class Actor:
    """Celui qui agit : identifiant, droits effectifs dans SON entreprise, identifiant de requête."""

    id: str
    permissions: frozenset[str]
    known: frozenset[str]
    is_owner: bool = False
    request_id: str = ""
    support: bool = False  # C5 : action d'un opérateur Vorpal, marquée dans le journal


@dataclass(frozen=True)
class Member:
    id: str  # identifiant de l'utilisateur
    email: str
    nom: str
    role_id: str
    role_code: str
    role_nom: str
    actif: bool  # appartenance à CETTE entreprise
    compte_actif: bool  # compte global (désactivé seulement par l'administrateur Vorpal)
    must_change_password: bool
    version: int
    cree_le: datetime
    modifie_le: datetime | None


@dataclass(frozen=True)
class MemberResult:
    member: Member
    before: dict[str, object]
    after: dict[str, object]
    changed: bool = True
    temporary_password: str | None = field(default=None, repr=False)


@dataclass(frozen=True)
class CompanyProfile:
    id: str
    slug: str
    nom: str
    statut: str
    nif: str | None
    rccm: str | None
    adresse: str | None
    version: int
    modifie_le: datetime


@dataclass(frozen=True)
class CompanyResult:
    profile: CompanyProfile
    before: dict[str, object]
    after: dict[str, object]
    changed: bool


# -- lecture ----------------------------------------------------------------------------------
def _members_query(entreprise_id: str) -> Any:
    return (
        select(Appartenance, Utilisateur, Role)
        .join(Utilisateur, Utilisateur.id == Appartenance.utilisateur_id)
        .join(Role, Role.id == Appartenance.role_id)
        .where(Appartenance.entreprise_id == entreprise_id)
    )


def _member(link: Appartenance, user: Utilisateur, role: Role) -> Member:
    return Member(
        id=user.id,
        email=user.email,
        nom=user.nom,
        role_id=role.id,
        role_code=role.code,
        role_nom=role.nom,
        actif=link.actif,
        compte_actif=user.actif,
        must_change_password=user.mot_de_passe_temporaire,
        version=link.version,
        cree_le=link.cree_le,
        modifie_le=link.modifie_le,
    )


def list_members(db: Session, entreprise_id: str) -> list[Member]:
    """Tous les membres (actifs ou non) de l'entreprise, jamais ceux d'une autre."""
    rows = db.execute(_members_query(entreprise_id)).all()
    return [_member(link, user, role) for link, user, role in rows]


def _load(
    db: Session, entreprise_id: str, user_id: str
) -> tuple[Appartenance, Utilisateur, Role]:
    row = db.execute(
        _members_query(entreprise_id).where(Appartenance.utilisateur_id == user_id)
    ).one_or_none()
    if row is None:  # inconnu OU d'une autre entreprise : même réponse (pas d'oracle)
        raise UserNotFoundError()
    link, user, role = row
    return link, user, role


def get_member(db: Session, entreprise_id: str, user_id: str) -> Member:
    link, user, role = _load(db, entreprise_id, user_id)
    return _member(link, user, role)


def list_roles(db: Session, entreprise_id: str) -> list[Role]:
    """Rôles de l'entreprise (copies créées au provisionnement), triés par code."""
    stmt = select(Role).where(Role.entreprise_id == entreprise_id).order_by(Role.code)
    return list(db.scalars(stmt))


def _company_role(db: Session, entreprise_id: str, role_id: str) -> Role:
    role = db.scalar(select(Role).where(Role.id == role_id, Role.entreprise_id == entreprise_id))
    if role is None:  # inconnu ou d'une autre entreprise (ou rôle par défaut) : même réponse
        raise RoleNotFoundError()
    return role


# -- règles de droit --------------------------------------------------------------------------
def can_assign(actor: Actor, role: Role) -> bool:
    """Le rôle est attribuable : propriétaire seulement par un propriétaire, et aucune élévation."""
    if role.code == OWNER_CODE and not actor.is_owner:
        return False
    needed = frozenset(p for p in role.permissions if p in actor.known)
    return needed <= actor.permissions


def _check_assignable(actor: Actor, role: Role) -> None:
    if not can_assign(actor, role):
        raise RoleForbiddenError()


def _check_can_manage(actor: Actor, target_role_code: str) -> None:
    if target_role_code == OWNER_CODE and not actor.is_owner:
        raise RoleForbiddenError("Seul un propriétaire peut modifier un propriétaire.")


def _check_version(current: int, expected: int | None) -> None:
    if expected is not None and expected != current:
        raise VersionConflictError(current)


# -- verrou et invariant « dernier propriétaire » ---------------------------------------------
def lock_company(db: Session, entreprise_id: str, now: datetime) -> None:
    """Sérialise les écritures d'équipe d'une entreprise (verrou tenu jusqu'à la fin de la transaction).

    Une mise à jour de la ligne de l'entreprise est la PREMIÈRE instruction : verrou de ligne sous
    PostgreSQL (les autres écritures attendent, puis relisent l'état validé), verrou d'écriture
    sous SQLite. Le décompte des propriétaires se fait ensuite, sous verrou.
    """
    result = cast(
        "CursorResult[Any]",
        db.execute(update(Entreprise).where(Entreprise.id == entreprise_id).values(modifie_le=now)),
    )
    if result.rowcount != 1:
        raise CompanyNotFoundError()


def _active_owner_count(db: Session, entreprise_id: str) -> int:
    stmt = (
        select(func.count())
        .select_from(Appartenance)
        .join(Role, Role.id == Appartenance.role_id)
        .join(Utilisateur, Utilisateur.id == Appartenance.utilisateur_id)
        .where(
            Appartenance.entreprise_id == entreprise_id,
            Appartenance.actif.is_(True),
            Utilisateur.actif.is_(True),
            Role.code == OWNER_CODE,
        )
    )
    return int(db.scalar(stmt) or 0)


def _protect_last_owner(db: Session, entreprise_id: str, link: Appartenance, role: Role) -> None:
    """Refuse de retirer le rôle effectif d'un propriétaire actif s'il est le seul."""
    if link.actif and role.code == OWNER_CODE and _active_owner_count(db, entreprise_id) < 2:
        raise LastOwnerError()


# -- journal de contrôle ----------------------------------------------------------------------
def _journal(
    db: Session,
    actor_id: str | None,
    entreprise_id: str,
    action: str,
    details: dict[str, object],
    request_id: str,
) -> None:
    """Trace dans la même transaction : auteur, cible, champs modifiés, requête. JAMAIS de secret."""
    db.add(
        JournalControle(
            acteur_id=actor_id,
            entreprise_id=entreprise_id,
            action=action,
            details={**details, "request_id": request_id},
        )
    )


def _snapshot(member: Member) -> dict[str, object]:
    return {"role": member.role_code, "actif": member.actif}


def _revoke_company_sessions(
    db: Session, user_id: str, entreprise_id: str, now: datetime
) -> None:
    db.execute(
        update(SessionModel)
        .where(
            SessionModel.utilisateur_id == user_id,
            SessionModel.entreprise_id == entreprise_id,
            SessionModel.revoque_le.is_(None),
        )
        .values(revoque_le=now)
    )


def _touch(link: Appartenance, now: datetime) -> None:
    link.version += 1
    link.modifie_le = now


# -- membres : écritures ----------------------------------------------------------------------
def create_member(
    db: Session,
    *,
    entreprise_id: str,
    actor: Actor,
    email: str,
    nom: str,
    role_id: str,
    hasher: PasswordService,
    now: datetime,
) -> MemberResult:
    """Crée un NOUVEAU compte avec mot de passe temporaire et l'ajoute à l'entreprise.

    Un identifiant déjà pris (dans cette entreprise ou une autre) donne la même erreur générique
    ``user_exists`` : le rattachement d'un compte existant est reporté à une brique d'invitation.
    """
    role = _company_role(db, entreprise_id, role_id)
    _check_assignable(actor, role)
    try:
        user, temporary = create_user_with_temporary_password(
            db, email=email, nom=nom, hasher=hasher
        )
    except DuplicateEmailError as exc:
        raise UserExistsError() from exc
    db.add(
        Appartenance(
            utilisateur_id=user.id,
            entreprise_id=entreprise_id,
            role_id=role.id,
            actif=True,
            version=1,
            modifie_le=now,
        )
    )
    try:
        db.flush()
    except IntegrityError as exc:
        raise UserExistsError() from exc
    member = get_member(db, entreprise_id, user.id)
    after: dict[str, object] = {"email": member.email, "nom": member.nom, **_snapshot(member)}
    _journal(db, actor.id, entreprise_id, "user.create", {"cible": user.id, "apres": after},
             actor.request_id)
    return MemberResult(member, {}, after, True, temporary)


def change_role(
    db: Session,
    *,
    entreprise_id: str,
    actor: Actor,
    user_id: str,
    role_id: str,
    expected_version: int | None,
    now: datetime,
) -> MemberResult:
    lock_company(db, entreprise_id, now)
    link, user, role = _load(db, entreprise_id, user_id)
    current = _member(link, user, role)
    _check_version(link.version, expected_version)
    _check_can_manage(actor, role.code)
    new_role = _company_role(db, entreprise_id, role_id)
    _check_assignable(actor, new_role)
    if new_role.id == role.id:
        return MemberResult(current, _snapshot(current), _snapshot(current), changed=False)
    if role.code == OWNER_CODE:
        _protect_last_owner(db, entreprise_id, link, role)
    if user.id == actor.id:
        raise SelfChangeError()
    link.role_id = new_role.id
    _touch(link, now)
    db.flush()
    updated = get_member(db, entreprise_id, user_id)
    _journal(
        db, actor.id, entreprise_id, "user.role_change",
        {"cible": user_id, "avant": _snapshot(current), "apres": _snapshot(updated)},
        actor.request_id,
    )
    return MemberResult(updated, _snapshot(current), _snapshot(updated))


def set_member_active(
    db: Session,
    *,
    entreprise_id: str,
    actor: Actor,
    user_id: str,
    active: bool,
    expected_version: int | None,
    now: datetime,
) -> MemberResult:
    """Désactive ou réactive l'APPARTENANCE (jamais le compte global)."""
    lock_company(db, entreprise_id, now)
    link, user, role = _load(db, entreprise_id, user_id)
    current = _member(link, user, role)
    _check_version(link.version, expected_version)
    _check_can_manage(actor, role.code)
    if not active:
        _protect_last_owner(db, entreprise_id, link, role)
    if user.id == actor.id:
        raise SelfChangeError()
    if link.actif == active:
        return MemberResult(current, _snapshot(current), _snapshot(current), changed=False)
    if active:
        if not user.actif:
            raise UserDisabledError()
        _check_assignable(actor, role)  # pas de retour d'un rôle que l'on ne pourrait pas donner
    link.actif = active
    _touch(link, now)
    if not active:
        _revoke_company_sessions(db, user_id, entreprise_id, now)
    db.flush()
    updated = get_member(db, entreprise_id, user_id)
    _journal(
        db, actor.id, entreprise_id, "user.reactivate" if active else "user.deactivate",
        {"cible": user_id, "avant": _snapshot(current), "apres": _snapshot(updated)},
        actor.request_id,
    )
    return MemberResult(updated, _snapshot(current), _snapshot(updated))


def reset_member_password(
    db: Session,
    *,
    entreprise_id: str,
    actor: Actor,
    user_id: str,
    expected_version: int | None,
    hasher: PasswordService,
    now: datetime,
) -> MemberResult:
    """Mot de passe temporaire (8 caractères) rendu UNE fois ; sessions de la personne révoquées."""
    link, user, role = _load(db, entreprise_id, user_id)
    current = _member(link, user, role)
    _check_version(link.version, expected_version)
    _check_can_manage(actor, role.code)
    if user.id == actor.id:
        raise SelfChangeError()
    if not link.actif or not user.actif:
        raise UserDisabledError()
    elsewhere = db.scalar(
        select(func.count())
        .select_from(Appartenance)
        .where(
            Appartenance.utilisateur_id == user_id,
            Appartenance.entreprise_id != entreprise_id,
            Appartenance.actif.is_(True),
        )
    )
    if elsewhere:
        raise UserSharedError()
    temporary = reset_password(db, user_id, hasher=hasher, now=now)
    _touch(link, now)
    db.flush()
    updated = get_member(db, entreprise_id, user_id)
    # Le mot de passe temporaire n'entre JAMAIS dans la trace : seulement le fait.
    _journal(
        db, actor.id, entreprise_id, "user.password_reset",
        {"cible": user_id, "champs": ["mot_de_passe"]}, actor.request_id,
    )
    return MemberResult(
        updated, {"must_change_password": current.must_change_password},
        {"must_change_password": True}, True, temporary,
    )


# -- profil de l'entreprise -------------------------------------------------------------------
PROFILE_FIELDS = ("nom", "nif", "rccm", "adresse")
# A_VALIDER : aucune règle fiscale inventée ; longueur et jeu de caractères raisonnables seulement.
_ID_NUMBER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ./_-]{0,63}$")
_MAX_NOM, _MAX_ADRESSE = 200, 500


def _invalid(name: str, why: str) -> ValidationError:
    return ValidationError(f"Champ « {name} » invalide : {why}.", code="invalid_company_field")


def validate_profile_value(name: str, raw: str | None) -> str | None:
    """Valeur normalisée d'un champ du profil ; ``None`` = champ vidé (sauf le nom, obligatoire)."""
    if name not in PROFILE_FIELDS:
        raise _invalid(name, "champ inconnu")
    value = unicodedata.normalize("NFC", raw).strip() if raw is not None else ""
    if name == "nom":
        if not value or len(value) > _MAX_NOM:
            raise _invalid(name, f"1 à {_MAX_NOM} caractères")
    if any(unicodedata.category(ch).startswith("C") and ch != "\n" for ch in value):
        raise _invalid(name, "caractères de contrôle interdits")
    if not value:
        return None
    if name in ("nif", "rccm") and not _ID_NUMBER.fullmatch(value):
        raise _invalid(name, "64 caractères au plus : lettres, chiffres, espace, . / _ -")
    if name == "adresse" and len(value) > _MAX_ADRESSE:
        raise _invalid(name, f"{_MAX_ADRESSE} caractères au plus")
    return value


def _profile(row: Entreprise) -> CompanyProfile:
    return CompanyProfile(
        id=row.id, slug=row.slug, nom=row.nom, statut=row.statut, nif=row.nif, rccm=row.rccm,
        adresse=row.adresse, version=row.version, modifie_le=row.modifie_le,
    )


def get_company(db: Session, entreprise_id: str) -> CompanyProfile:
    row = db.get(Entreprise, entreprise_id)
    if row is None:
        raise CompanyNotFoundError()
    return _profile(row)


def _fields_of(row: Entreprise) -> dict[str, object]:
    return {name: getattr(row, name) for name in PROFILE_FIELDS}


def update_company(
    db: Session,
    *,
    entreprise_id: str,
    actor: Actor | None,
    changes: Mapping[str, str | None],
    expected_version: int | None,
    now: datetime,
    action: str = "company.update",
) -> CompanyResult:
    """Modifie le profil (le slug et le statut ne sont pas éditables ici). ``changes`` : champs fournis."""
    cleaned = {name: validate_profile_value(name, raw) for name, raw in changes.items()}
    row = db.get(Entreprise, entreprise_id)
    if row is None:
        raise CompanyNotFoundError()
    _check_version(row.version, expected_version)
    before = _fields_of(row)
    delta = {name: value for name, value in cleaned.items() if before[name] != value}
    if not delta:
        return CompanyResult(_profile(row), before, before, changed=False)
    result = cast(
        "CursorResult[Any]",
        db.execute(
            update(Entreprise)
            .where(Entreprise.id == entreprise_id, Entreprise.version == row.version)
            .values(**delta, version=row.version + 1, modifie_le=now)
        ),
    )
    if result.rowcount != 1:  # modifié entre la lecture et l'écriture
        db.refresh(row)
        raise VersionConflictError(row.version)
    db.refresh(row)
    after = _fields_of(row)
    _journal(
        db, actor.id if actor else None, entreprise_id, action,
        {"champs": sorted(delta), "avant": {k: before[k] for k in delta},
         "apres": {k: after[k] for k in delta},
         **({"support": True} if actor is not None and actor.support else {})},
        actor.request_id if actor else "",
    )
    return CompanyResult(_profile(row), before, after, True)


# Clés acceptées par la reprise d'un ancien profil JSON (format NON confirmé : voir RAPPORT_D6).
_IMPORT_ALIASES: dict[str, tuple[str, ...]] = {
    "nom": ("nom", "name", "company_name", "raison_sociale"),
    "nif": ("nif", "NIF", "tax_id"),
    "rccm": ("rccm", "RCCM"),
    "adresse": ("adresse", "address"),
}


def import_company_profile(
    db: Session,
    *,
    slug: str,
    data: Mapping[str, Any],
    now: datetime,
    overwrite: bool = False,
) -> tuple[CompanyResult, list[str]]:
    """Reprise idempotente d'un profil JSON existant : ne remplit que les champs VIDES.

    ``overwrite=True`` remplace aussi les champs déjà renseignés. Relancer la reprise ne change
    rien (aucune nouvelle version). Retourne le résultat et les clés du JSON ignorées.
    """
    row = db.scalar(select(Entreprise).where(Entreprise.slug == slug))
    if row is None:
        raise CompanyNotFoundError()
    changes: dict[str, str | None] = {}
    used: set[str] = set()
    for name, aliases in _IMPORT_ALIASES.items():
        for alias in aliases:
            value = data.get(alias)
            if isinstance(value, str) and value.strip():
                used.add(alias)
                if overwrite or not getattr(row, name):
                    changes[name] = value
                break
    ignored = sorted(str(k) for k in data if k not in used)
    result = update_company(
        db, entreprise_id=row.id, actor=None, changes=changes, expected_version=None, now=now,
        action="company.import",
    )
    return result, ignored


# -- postes de bureau (J6b, ADR-059) ----------------------------------------------------------
DESKTOP_PREFIX = "bureau-"


class DeviceNotFoundError(NotFoundError):
    def __init__(self) -> None:
        super().__init__("Poste introuvable.", code="device_not_found")


def device_rows(
    db: Session, entreprise_id: str, device_id: str | None = None
) -> list[tuple[Appareil, Utilisateur, Role]]:
    """Postes de bureau des membres (même désactivés) d'UNE entreprise."""
    stmt = (
        select(Appareil, Utilisateur, Role)
        .join(Utilisateur, Utilisateur.id == Appareil.utilisateur_id)
        .join(Appartenance, Appartenance.utilisateur_id == Utilisateur.id)
        .join(Role, Role.id == Appartenance.role_id)
        .where(
            Appartenance.entreprise_id == entreprise_id,
            Appareil.device_id.startswith(DESKTOP_PREFIX),
        )
        .order_by(Appareil.device_id, Utilisateur.email)
    )
    if device_id is not None:
        stmt = stmt.where(Appareil.device_id == device_id)
    return [(row[0], row[1], row[2]) for row in db.execute(stmt).all()]


def revoke_device(
    db: Session, *, entreprise_id: str, actor: Actor, device_id: str, now: datetime
) -> bool:
    """Révoque un poste pour cette entreprise ; ``False`` s'il l'était déjà.

    Un compte partagé avec une autre entreprise bloque l'action (``user_shared``) : la ligne du
    poste est commune, la révoquer agirait chez l'autre entreprise.
    """
    lock_company(db, entreprise_id, now)
    rows = device_rows(db, entreprise_id, device_id)
    if not rows:
        raise DeviceNotFoundError()
    for _device, user, role in rows:
        _check_can_manage(actor, role.code)
        other = db.scalar(
            select(func.count())
            .select_from(Appartenance)
            .where(
                Appartenance.utilisateur_id == user.id,
                Appartenance.entreprise_id != entreprise_id,
            )
        )
        if other:
            raise UserSharedError()
    active = [device for device, _user, _role in rows if device.revoque_le is None]
    for device in active:
        device.revoque_le = now
    close_poste_sessions(
        db,
        device_id,
        [user.id for _device, user, _role in rows],
        now=now,
        entreprise_id=entreprise_id,
    )
    if active:
        _journal(
            db, actor.id, entreprise_id, "device.revoke", {"cible": device_id}, actor.request_id
        )
    return bool(active)
