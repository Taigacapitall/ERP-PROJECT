"""Tests de la brique B6 : rôles par défaut, matrice, refus par défaut, conversion en User."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from vorpal.core.security import User
from vorpal.plateforme.catalog import load_catalog, load_modules
from vorpal.plateforme.control.models import Appartenance, Entreprise, Role, Utilisateur
from vorpal.plateforme.security import rbac
from vorpal.plateforme.security.rbac import (
    DEFAULT_ROLES_PATH,
    PLATEFORME_PERMISSIONS,
    RbacError,
    build_authorization,
    core_user,
    install_default_roles,
    is_allowed,
    known_permissions,
    load_default_roles,
    parse_roles,
)

ENTRIES = load_catalog()
KNOWN = known_permissions(ENTRIES)
ROLES = (
    "proprietaire", "administrateur", "comptable", "vendeur", "acheteur", "magasinier", "lecteur",
)

# Matrice de l'annexe A du cahier v1.1, écrite indépendamment du JSON.
# Ordre : Prop, Adm, Cpt, Vnd, Ach, Mag, Lec.
_P, _A, _C, _V, _H, _M, _L = ROLES
EXPECTED: dict[str, set[str]] = {
    "ventes.view": {_P, _A, _C, _V, _L},
    "ventes.create": {_P, _A, _V},
    "ventes.confirm": {_P, _A, _V},
    "ventes.admin": {_P, _A},
    "achats.view": {_P, _A, _C, _H, _M, _L},
    "achats.create": {_P, _A, _H},
    "achats.approve": {_P, _A, _H},
    "achats.receive": {_P, _A, _H, _M},
    "achats.landed_cost": {_P, _A, _H, _M},
    "achats.admin": {_P, _A},
    "stock.view": {_P, _A, _C, _H, _M, _L},
    "stock.create": {_P, _A, _M},
    "stock.inventory": {_P, _A, _M},
    "stock.admin": {_P, _A},
    "dgi.view": {_P, _A, _C, _V},
    "dgi.certify": {_P, _A, _C},
    "dgi.credit_note": {_P, _A, _C},
    "dgi.admin": {_P, _A},
    "compta.view": {_P, _A, _C, _L},
    "compta.post": {_P, _A, _C},
    "compta.admin": {_P, _A},
    "tresorerie.view": {_P, _A, _C, _V, _L},
    "tresorerie.report": {_P, _A, _C, _L},
    "tresorerie.record": {_P, _A, _C},
    "tresorerie.count": {_P, _A, _C, _V},
    "tresorerie.approve": {_P, _A, _C},
    "tresorerie.admin": {_P, _A},
    "plateforme.users": {_P, _A},
    "plateforme.company": {_P, _A},
    "plateforme.backup": {_P, _A},
    "plateforme.audit": {_P, _A},
    "plateforme.import": {_P, _A, _C, _V},
    "plateforme.support": {_P},
    "plateforme.subscription": {_P},
}


def _roles() -> dict[str, rbac.RoleDefinition]:
    return {r.code: r for r in load_default_roles(KNOWN)}


def _raw() -> dict[str, object]:
    return json.loads(DEFAULT_ROLES_PATH.read_text(encoding="utf-8"))


# -- Matrice et validation ------------------------------------------------------------------------
def test_expected_matrix_covers_every_known_permission() -> None:
    assert set(EXPECTED) == KNOWN


@pytest.mark.parametrize("permission", sorted(EXPECTED))
@pytest.mark.parametrize("role", ROLES)
def test_matrix_role_x_permission(role: str, permission: str) -> None:
    assert (permission in _roles()[role].permissions) == (role in EXPECTED[permission])


def test_default_roles_are_the_seven_expected() -> None:
    assert tuple(_roles()) == ROLES


def test_owner_has_all_known_permissions() -> None:
    assert _roles()["proprietaire"].permissions == KNOWN


def test_only_owner_has_support_and_subscription() -> None:
    for code, role in _roles().items():
        has = {"plateforme.support", "plateforme.subscription"} & role.permissions
        assert bool(has) == (code == "proprietaire")


def test_every_manifest_permission_is_assignable() -> None:
    """Toute permission déclarée dans un manifeste de module chargé est attribuable."""
    result = load_modules(ENTRIES)
    declared: set[str] = set()
    for module_class in result.loaded.values():
        declared.update(module_class.manifest.permissions)
    assert declared, "aucun module chargé : test vide"
    assert declared <= KNOWN
    assert declared <= _roles()["proprietaire"].permissions


def test_every_catalog_permission_is_granted_to_at_least_the_owner() -> None:
    owner = _roles()["proprietaire"].permissions
    for entry in ENTRIES:
        assert set(entry.permissions) <= owner


def test_default_roles_json_contains_no_unknown_permission() -> None:
    for raw in _raw()["roles"]:  # type: ignore[attr-defined]
        assert set(raw.get("permissions", [])) <= KNOWN


def test_validator_rejects_unknown_permission() -> None:
    data = copy.deepcopy(_raw())
    data["roles"][1]["permissions"].append("ventes.inexistante")  # type: ignore[index]
    with pytest.raises(RbacError, match=r"ventes\.inexistante"):
        parse_roles(data, KNOWN)


def test_validator_rejects_permission_known_to_nobody_even_if_plausible() -> None:
    data = copy.deepcopy(_raw())
    data["roles"][3]["permissions"].append("compta.delete")  # type: ignore[index]
    with pytest.raises(RbacError):
        parse_roles(data, KNOWN)


def test_validator_rejects_duplicates_and_missing_roles() -> None:
    data = copy.deepcopy(_raw())
    data["roles"][2]["permissions"].append("ventes.view")  # type: ignore[index]
    with pytest.raises(RbacError, match="double"):
        parse_roles(data, KNOWN)
    data = copy.deepcopy(_raw())
    data["roles"].append(copy.deepcopy(data["roles"][-1]))  # type: ignore[attr-defined]
    with pytest.raises(RbacError, match="double"):
        parse_roles(data, KNOWN)
    data = copy.deepcopy(_raw())
    del data["roles"][-1]  # type: ignore[attr-defined]
    with pytest.raises(RbacError, match="manquant"):
        parse_roles(data, KNOWN)


def test_validator_rejects_all_permissions_on_non_owner_and_missing_on_owner() -> None:
    data = copy.deepcopy(_raw())
    data["roles"][1]["all_permissions"] = True  # type: ignore[index]
    with pytest.raises(RbacError, match="propriétaire"):
        parse_roles(data, KNOWN)
    data = copy.deepcopy(_raw())
    data["roles"][0]["all_permissions"] = False  # type: ignore[index]
    with pytest.raises(RbacError, match="propriétaire"):
        parse_roles(data, KNOWN)


@pytest.mark.parametrize("bad", [None, [], {"roles": "x"}, {"roles": [1]}])
def test_validator_rejects_malformed_documents(bad: object) -> None:
    with pytest.raises(RbacError):
        parse_roles(bad, KNOWN)


def test_load_default_roles_unreadable_file(tmp_path: Path) -> None:
    with pytest.raises(RbacError, match="illisibles"):
        load_default_roles(KNOWN, tmp_path / "absent.json")


def test_known_permissions_include_platform_and_exclude_nothing_from_catalog() -> None:
    assert set(PLATEFORME_PERMISSIONS) <= KNOWN
    assert len(PLATEFORME_PERMISSIONS) == 7


# -- Refus par défaut -----------------------------------------------------------------------------
def test_authorization_service_declares_all_active_permissions() -> None:
    service = build_authorization(ENTRIES)
    for permission in KNOWN:
        assert service.is_permission_declared(permission)


def test_undeclared_permission_is_denied_even_for_owner_role() -> None:
    service = build_authorization(ENTRIES)
    owner = _core_user_from_definition("proprietaire", extra={"fantome.tout"})
    assert not is_allowed(service, owner, "fantome.tout")


def _core_user_from_definition(
    code: str, extra: set[str] | None = None, active: bool = True
) -> User:
    from vorpal.core.security import Role as CoreRole

    perms = _roles()[code].permissions | frozenset(extra or ())
    return User(id="u", username="u", roles=(CoreRole(code, perms),), is_active=active)


@pytest.mark.parametrize("role", ROLES)
def test_is_allowed_follows_matrix_through_core_authorization(role: str) -> None:
    service = build_authorization(ENTRIES)
    user = _core_user_from_definition(role)
    for permission, allowed_roles in EXPECTED.items():
        assert is_allowed(service, user, permission) == (role in allowed_roles)


def test_user_without_role_has_no_right() -> None:
    service = build_authorization(ENTRIES)
    user = User(id="u", username="u")
    assert not any(is_allowed(service, user, p) for p in KNOWN)


@pytest.mark.parametrize("role", ROLES)
def test_inactive_user_has_no_right_whatever_the_role(role: str) -> None:
    service = build_authorization(ENTRIES)
    user = _core_user_from_definition(role, active=False)
    assert user.effective_permissions() == frozenset()
    assert not any(is_allowed(service, user, p) for p in KNOWN)


# -- Base de contrôle (SQLite et PostgreSQL) -----------------------------------------------------
def _member(db: Session, role: Role, email: str = "m@exemple.cd") -> tuple[Utilisateur, Entreprise]:
    company = db.scalars(select(Entreprise)).first() or Entreprise(
        slug="acme", nom="ACME", statut="active"
    )
    db.add(company)
    user = Utilisateur(email=email, nom="M")
    db.add(user)
    db.flush()
    db.add(Appartenance(utilisateur_id=user.id, entreprise_id=company.id, role_id=role.id))
    db.flush()
    return user, company


def test_install_default_roles_is_idempotent(db: Session) -> None:
    roles = list(_roles().values())
    first = install_default_roles(db, roles)
    second = install_default_roles(db, roles)
    assert {r.id for r in first.values()} == {r.id for r in second.values()}
    rows = db.scalars(select(Role).where(Role.entreprise_id.is_(None))).all()
    assert sorted(r.code for r in rows) == sorted(ROLES)
    assert set(first["proprietaire"].permissions) == KNOWN


def test_install_updates_owner_when_a_permission_appears(db: Session) -> None:
    roles = list(_roles().values())
    install_default_roles(db, roles)
    bigger = known_permissions(ENTRIES) | {"nouveau.view"}
    owner = rbac.RoleDefinition("proprietaire", {"fr": "Propriétaire"}, frozenset(bigger), True)
    installed = install_default_roles(db, [owner])
    assert "nouveau.view" in installed["proprietaire"].permissions


def test_core_user_for_each_default_role(db: Session) -> None:
    rows = install_default_roles(db, list(_roles().values()))
    service = build_authorization(ENTRIES)
    for i, role in enumerate(ROLES):
        user, company = _member(db, rows[role], email=f"u{i}@exemple.cd")
        core = core_user(db, user.id, company.id, KNOWN)
        assert core.is_active
        assert core.id == user.id
        assert [r.name for r in core.roles] == [role]
        for permission, allowed_roles in EXPECTED.items():
            assert is_allowed(service, core, permission) == (role in allowed_roles)


def test_core_user_inactive_user_has_no_right(db: Session) -> None:
    rows = install_default_roles(db, list(_roles().values()))
    user, company = _member(db, rows["proprietaire"])
    user.actif = False
    db.flush()
    core = core_user(db, user.id, company.id, KNOWN)
    assert not core.is_active
    assert core.effective_permissions() == frozenset()


def test_core_user_inactive_membership_or_other_company_has_no_right(db: Session) -> None:
    rows = install_default_roles(db, list(_roles().values()))
    user, company = _member(db, rows["proprietaire"])
    other = Entreprise(slug="autre", nom="Autre", statut="active")
    db.add(other)
    db.flush()
    assert core_user(db, user.id, other.id, KNOWN).effective_permissions() == frozenset()
    membership = db.scalars(select(Appartenance)).one()
    membership.actif = False
    db.flush()
    assert core_user(db, user.id, company.id, KNOWN).effective_permissions() == frozenset()


def test_core_user_unknown_user_has_no_right(db: Session) -> None:
    core = core_user(db, "inconnu", "inconnue", KNOWN)
    assert not core.is_active
    assert core.effective_permissions() == frozenset()


def test_core_user_ignores_unknown_permissions_stored_in_database(db: Session) -> None:
    role = Role(
        entreprise_id=None, code="special", nom="Spécial", permissions=["ventes.view", "zzz.root"]
    )
    db.add(role)
    db.flush()
    user, company = _member(db, role)
    perms = core_user(db, user.id, company.id, KNOWN).effective_permissions()
    assert perms == frozenset({"ventes.view"})


# -- B5 : rôles exigeant la double authentification -----------------------------------------------
def test_only_the_owner_requires_2fa_by_default() -> None:
    assert {code for code, role in _roles().items() if role.require_2fa} == {"proprietaire"}


def test_validator_rejects_a_non_boolean_require_2fa() -> None:
    data = copy.deepcopy(_raw())
    data["roles"][1]["require_2fa"] = "oui"  # type: ignore[index]
    with pytest.raises(RbacError, match="require_2fa"):
        parse_roles(data, KNOWN)


def test_install_default_roles_stores_the_2fa_requirement(db: Session) -> None:
    rows = install_default_roles(db, list(_roles().values()))
    assert {code for code, row in rows.items() if row.exige_2fa} == {"proprietaire"}


def test_company_role_keeps_its_own_2fa_setting_on_reinstall(db: Session) -> None:
    company = Entreprise(slug="acme", nom="ACME", statut="active")
    db.add(company)
    db.flush()
    roles = list(_roles().values())
    rows = install_default_roles(db, roles, entreprise_id=company.id)
    rows["administrateur"].exige_2fa = True
    rows["proprietaire"].exige_2fa = False
    db.flush()
    again = install_default_roles(db, roles, entreprise_id=company.id)
    assert again["administrateur"].exige_2fa is True
    assert again["proprietaire"].exige_2fa is False
