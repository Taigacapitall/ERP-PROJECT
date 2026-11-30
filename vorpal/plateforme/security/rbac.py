"""Rôles et permissions (brique B6).

- Les permissions viennent des manifestes des modules (via le catalogue C1) auxquelles
  s'ajoutent celles de la Plateforme (``PLATEFORME_PERMISSIONS``).
- Les rôles par défaut sont décrits dans ``data/default_roles.json`` (matrice de l'annexe A du
  cahier) et validés au chargement : une permission inconnue est rejetée.
- Le propriétaire reçoit toujours **toutes** les permissions connues (``all_permissions``).
- Refus par défaut : un utilisateur inactif, sans appartenance active ou sans rôle n'a aucun
  droit ; une permission non déclarée est refusée même si elle figure dans un rôle.

Les fonctions de base de données font un ``flush`` et ne valident jamais la transaction.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from vorpal.core.security import AuthorizationService, User
from vorpal.core.security import Role as CoreRole
from vorpal.plateforme.catalog import CatalogEntry
from vorpal.plateforme.control.models import Appartenance, Utilisateur
from vorpal.plateforme.control.models import Role as RoleRow

DEFAULT_ROLES_PATH = Path(__file__).resolve().parent.parent / "data" / "default_roles.json"
OWNER_CODE = "proprietaire"
PLATEFORME_MODULE = "plateforme"

# Permissions propres à la Plateforme (le catalogue ne les connaît pas).
PLATEFORME_PERMISSIONS: dict[str, str] = {
    "plateforme.users": "Gérer les utilisateurs et leurs rôles",
    "plateforme.company": "Modifier le profil de l'entreprise",
    "plateforme.backup": "Gérer les sauvegardes et l'export complet",
    "plateforme.audit": "Consulter le journal d'audit",
    "plateforme.import": "Importer des données (Excel, CSV)",
    "plateforme.support": "Gérer les octrois d'accès de support",
    "plateforme.subscription": "Gérer l'abonnement",
}

REQUIRED_ROLES = (
    "proprietaire", "administrateur", "comptable", "vendeur", "acheteur", "magasinier", "lecteur",
)


class RbacError(ValueError):
    """Les rôles ou permissions sont invalides (message en français)."""


@dataclass(frozen=True)
class RoleDefinition:
    code: str
    labels: dict[str, str] = field(default_factory=dict)
    permissions: frozenset[str] = field(default_factory=frozenset)
    all_permissions: bool = False
    require_2fa: bool = False  # B5 : le rôle impose la double authentification

    def label(self, lang: str = "fr") -> str:
        return self.labels.get(lang) or self.labels.get("fr") or self.code


def known_permissions(entries: list[CatalogEntry]) -> frozenset[str]:
    """Toutes les permissions attribuables : modules du catalogue + Plateforme."""
    perms: set[str] = set(PLATEFORME_PERMISSIONS)
    for entry in entries:
        perms.update(entry.permissions)
    return frozenset(perms)


def build_authorization(entries: list[CatalogEntry]) -> AuthorizationService:
    """Service d'autorisation du Core avec les permissions déclarées (hors modules archivés)."""
    service = AuthorizationService()
    for entry in entries:
        if not entry.is_archived and entry.permissions:
            service.register_module_permissions(entry.name, list(entry.permissions))
    service.register_module_permissions(PLATEFORME_MODULE, list(PLATEFORME_PERMISSIONS))
    return service


def is_allowed(service: AuthorizationService, user: User, permission: str) -> bool:
    """Refus par défaut : permission non déclarée, utilisateur inactif ou droit absent."""
    if not service.is_permission_declared(permission):
        return False
    return service.check(user, permission)


def _parse_role(raw: Any, index: int, known: frozenset[str]) -> RoleDefinition:
    where = f"rôle n°{index + 1}"
    if not isinstance(raw, dict):
        raise RbacError(f"{where} : objet attendu")
    code = raw.get("code")
    if not isinstance(code, str) or not code.isidentifier() or code != code.lower():
        raise RbacError(f"{where} : « code » doit être un identifiant en minuscules")
    where = f"rôle « {code} »"
    labels = raw.get("labels", {})
    if not isinstance(labels, dict) or not all(
        isinstance(k, str) and isinstance(v, str) for k, v in labels.items()
    ):
        raise RbacError(f"{where} : « labels » doit associer une langue à un libellé")
    perms = raw.get("permissions", [])
    if not isinstance(perms, list) or not all(isinstance(p, str) for p in perms):
        raise RbacError(f"{where} : « permissions » doit être une liste de textes")
    if len(set(perms)) != len(perms):
        raise RbacError(f"{where} : permission en double")
    unknown = sorted(set(perms) - known)
    if unknown:
        raise RbacError(f"{where} : permission(s) inconnue(s) : {', '.join(unknown)}")
    allp = raw.get("all_permissions", False)
    if not isinstance(allp, bool):
        raise RbacError(f"{where} : « all_permissions » doit être un booléen")
    if allp and code != OWNER_CODE:
        raise RbacError(f"{where} : seul le propriétaire peut avoir toutes les permissions")
    if code == OWNER_CODE and not allp:
        raise RbacError("le propriétaire doit avoir « all_permissions »")
    require_2fa = raw.get("require_2fa", False)
    if not isinstance(require_2fa, bool):
        raise RbacError(f"{where} : « require_2fa » doit être un booléen")
    granted = known if allp else frozenset(perms)
    return RoleDefinition(
        code=code,
        labels=dict(labels),
        permissions=granted,
        all_permissions=allp,
        require_2fa=require_2fa,
    )


def parse_roles(data: Any, known: frozenset[str]) -> list[RoleDefinition]:
    """Valide le contenu JSON des rôles ; rejette toute permission absente de ``known``."""
    if not isinstance(data, dict) or not isinstance(data.get("roles"), list):
        raise RbacError("le fichier doit être un objet avec une liste « roles »")
    roles = [_parse_role(raw, i, known) for i, raw in enumerate(data["roles"])]
    codes = [r.code for r in roles]
    if len(set(codes)) != len(codes):
        raise RbacError("code de rôle en double")
    missing = [c for c in REQUIRED_ROLES if c not in codes]
    if missing:
        raise RbacError(f"rôle(s) par défaut manquant(s) : {', '.join(missing)}")
    return roles


def load_default_roles(
    known: frozenset[str], path: Path | None = None
) -> list[RoleDefinition]:
    target = path or DEFAULT_ROLES_PATH
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RbacError(f"rôles illisibles ({target}) : {exc}") from exc
    return parse_roles(data, known)


def install_default_roles(
    db: Session, roles: list[RoleDefinition], entreprise_id: str | None = None
) -> dict[str, RoleRow]:
    """Crée ou met à jour les rôles (``entreprise_id`` NULL = rôles par défaut). Idempotent.

    À rappeler au démarrage et après l'ajout d'un module : le propriétaire reçoit alors les
    nouvelles permissions.
    """
    scope = (
        RoleRow.entreprise_id.is_(None)
        if entreprise_id is None
        else RoleRow.entreprise_id == entreprise_id
    )
    stmt = select(RoleRow).where(scope)
    existing = {row.code: row for row in db.scalars(stmt)}
    result: dict[str, RoleRow] = {}
    for role in roles:
        row = existing.get(role.code)
        perms = sorted(role.permissions)
        if row is None:
            row = RoleRow(
                entreprise_id=entreprise_id,
                code=role.code,
                nom=role.label("fr"),
                permissions=perms,
                exige_2fa=role.require_2fa,
            )
            db.add(row)
        else:
            row.nom = role.label("fr")
            row.permissions = perms
            if entreprise_id is None:  # un rôle d'entreprise garde le réglage de l'entreprise
                row.exige_2fa = role.require_2fa
        result[role.code] = row
    db.flush()
    return result


def core_user(
    db: Session, utilisateur_id: str, entreprise_id: str, known: frozenset[str]
) -> User:
    """Construit le ``User`` du Core pour une entreprise (l'entreprise vient de la session).

    Aucun droit si : utilisateur absent ou inactif, appartenance absente ou inactive, rôle
    sans permission. Les permissions inconnues d'un rôle en base sont ignorées.
    """
    utilisateur = db.get(Utilisateur, utilisateur_id)
    if utilisateur is None:
        return User(id=utilisateur_id, username="", is_active=False)
    username = utilisateur.email
    if not utilisateur.actif:
        return User(id=utilisateur.id, username=username, is_active=False)
    row = db.execute(
        select(RoleRow)
        .join(Appartenance, Appartenance.role_id == RoleRow.id)
        .where(
            Appartenance.utilisateur_id == utilisateur_id,
            Appartenance.entreprise_id == entreprise_id,
            Appartenance.actif.is_(True),
        )
    ).scalar_one_or_none()
    if row is None:
        return User(id=utilisateur.id, username=username, is_active=False)
    perms = frozenset(p for p in row.permissions if p in known)
    return User(
        id=utilisateur.id,
        username=username,
        roles=(CoreRole(name=row.code, permissions=perms),),
    )
