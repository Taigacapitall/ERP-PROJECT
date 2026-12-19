"""Réponses D6 « utilisateurs et rôles » (``/users``, ``/roles``) : décrivent ``routes/users.py``."""

from __future__ import annotations

from vorpal.plateforme.api.schemas.base import IsoDateTimeUtc, Page, ResponseModel, VersionStamp


class MemberRoleOut(ResponseModel):
    id: str
    code: str
    nom: str


class MemberOut(ResponseModel):
    """Membre de l'entreprise (``_member_json``)."""

    id: str
    email: str
    nom: str
    role: MemberRoleOut
    actif: bool
    compte_actif: bool
    must_change_password: bool
    created_at: IsoDateTimeUtc


class MemberDetailOut(MemberOut, VersionStamp):
    """Détail et résultat des écritures (``_full_json``) ; identique à un élément de liste."""


class MemberCreatedOut(MemberDetailOut):
    """``POST /users`` : le mot de passe temporaire n'est rendu qu'une fois (``null`` lors d'un rejeu)."""

    temporary_password: str | None


class MemberPasswordResetOut(MemberDetailOut):
    """``POST /users/{id}/reset-password`` : mot de passe temporaire rendu une seule fois."""

    temporary_password: str


class MemberPage(Page[MemberDetailOut]):
    pass


class RoleOut(ResponseModel):
    id: str
    code: str
    nom: str
    exige_2fa: bool
    assignable: bool


class RoleList(ResponseModel):
    """``GET /roles`` : liste complète, sans curseur."""

    items: list[RoleOut]


__all__ = [
    "MemberCreatedOut",
    "MemberDetailOut",
    "MemberOut",
    "MemberPage",
    "MemberPasswordResetOut",
    "MemberRoleOut",
    "RoleList",
    "RoleOut",
]
