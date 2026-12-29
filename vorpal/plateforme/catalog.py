"""Catalogue des modules : description, validation et chargement dynamique (ADR-002, brique C1).

Le catalogue (``data/modules_catalog.json``) décrit chaque module : identifiant, classe,
maturité, dépendances, permissions et entrées de navigation. Un module absent, archivé ou dont
l'import échoue est ignoré et signalé : il ne bloque jamais le démarrage. Les modules ne sont ni
instanciés ni démarrés ici. Rien d'indisponible n'est présenté comme opérationnel : la
navigation ne contient que des modules chargés, non archivés et assez mûrs.
"""

from __future__ import annotations

import importlib
import json
import logging
import re
from collections.abc import Collection
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from vorpal.core.module import BaseModule

Maturity = Literal["stable", "beta", "experimental", "archived"]
ModuleAvailability = Literal["available", "absent", "archived", "invalid"]

#: Ordre de maturité, du moins mûr au plus mûr.
MATURITY_RANK: dict[str, int] = {"archived": 0, "experimental": 1, "beta": 2, "stable": 3}
LANGUAGES: tuple[str, ...] = ("fr", "en")
DEFAULT_CATALOG_PATH = Path(__file__).parent / "data" / "modules_catalog.json"

_ID = re.compile(r"^[a-z][a-z0-9_]*$")
_CLASS = re.compile(r"^[A-Za-z_][\w.]*:[A-Za-z_]\w*$")
_PERMISSION = re.compile(r"^[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*$")
_ROUTE = re.compile(r"^/[a-z0-9_-]+(/[a-z0-9_-]+)*$")
_ENTRY_KEYS = {"id", "label", "class", "maturity", "depends", "permissions", "manual_activation", "navigation"}
_NAV_KEYS = {"route", "label"}


class CatalogError(ValueError):
    """Le catalogue est invalide (message en français, avec l'emplacement de l'erreur)."""


@dataclass(frozen=True)
class NavItem:
    route: str
    labels: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class CatalogEntry:
    name: str
    module_path: str
    class_name: str
    status: Literal["active", "archived"] = "active"
    labels: dict[str, str] = field(default_factory=dict)
    maturity: Maturity = "experimental"
    depends: tuple[str, ...] = ()
    permissions: tuple[str, ...] = ()
    navigation: tuple[NavItem, ...] = ()
    manual_activation: bool = False  # jamais activé par défaut à la création d'une entreprise

    @property
    def is_archived(self) -> bool:
        return self.status == "archived" or self.maturity == "archived"


@dataclass
class LoadResult:
    loaded: dict[str, type[BaseModule]] = field(default_factory=dict)
    skipped: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class ModuleStatus:
    name: str
    maturity: Maturity
    state: ModuleAvailability
    detail: str = ""

    @property
    def operational(self) -> bool:
        """Chargé et non archivé. L'expérimental est opérationnel mais jamais mis en avant."""
        return self.state == "available"


@dataclass(frozen=True)
class NavLink:
    module: str
    route: str
    labels: dict[str, str]


def _labels(raw: Any, where: str) -> dict[str, str]:
    if not isinstance(raw, dict):
        raise CatalogError(f"{where} : libellés attendus sous la forme {{'fr': ..., 'en': ...}}")
    missing = [lang for lang in LANGUAGES if not str(raw.get(lang, "")).strip()]
    if missing:
        raise CatalogError(f"{where} : libellé manquant pour {', '.join(missing)}")
    return {lang: str(raw[lang]).strip() for lang in LANGUAGES}


def _string_list(raw: Any, where: str) -> list[str]:
    if not isinstance(raw, list) or not all(isinstance(x, str) for x in raw):
        raise CatalogError(f"{where} : liste de chaînes attendue")
    return list(raw)


def _boolean(raw: Any, where: str) -> bool:
    if not isinstance(raw, bool):
        raise CatalogError(f"{where} : booléen attendu")
    return raw


def _parse_entry(raw: Any, index: int) -> CatalogEntry:
    if not isinstance(raw, dict):
        raise CatalogError(f"modules[{index}] : objet attendu")
    name = raw.get("id")
    where = f"module {name!r}" if isinstance(name, str) else f"modules[{index}]"
    if not isinstance(name, str) or not _ID.match(name):
        raise CatalogError(f"{where} : identifiant invalide (minuscules, chiffres, _)")
    unknown = sorted(set(raw) - _ENTRY_KEYS)
    if unknown:
        raise CatalogError(f"{where} : clés inconnues {unknown}")
    class_ref = raw.get("class")
    if not isinstance(class_ref, str) or not _CLASS.match(class_ref):
        raise CatalogError(f"{where} : « class » doit valoir 'chemin.du.module:NomDeClasse'")
    module_path, class_name = class_ref.split(":")
    maturity = raw.get("maturity")
    if maturity not in MATURITY_RANK:
        raise CatalogError(f"{where} : maturité inconnue {maturity!r} ({sorted(MATURITY_RANK)})")
    permissions = _string_list(raw.get("permissions", []), f"{where}.permissions")
    for perm in permissions:
        if not _PERMISSION.match(perm):
            raise CatalogError(f"{where} : permission invalide {perm!r} (forme 'domaine.action')")
    if len(set(permissions)) != len(permissions):
        raise CatalogError(f"{where} : permission en double")
    depends = _string_list(raw.get("depends", []), f"{where}.depends")
    navigation = tuple(_parse_nav(n, name, where) for n in raw.get("navigation", []))
    if maturity == "archived" and navigation:
        raise CatalogError(f"{where} : un module archivé n'a aucune entrée de navigation")
    return CatalogEntry(
        name=name,
        module_path=module_path,
        class_name=class_name,
        status="archived" if maturity == "archived" else "active",
        labels=_labels(raw.get("label"), f"{where}.label"),
        maturity=maturity,
        depends=tuple(depends),
        permissions=tuple(permissions),
        navigation=navigation,
        manual_activation=_boolean(raw.get("manual_activation", False), f"{where}.manual_activation"),
    )


def _parse_nav(raw: Any, module: str, where: str) -> NavItem:
    if not isinstance(raw, dict) or set(raw) != _NAV_KEYS:
        raise CatalogError(f"{where}.navigation : objet {{'route', 'label'}} attendu")
    route = raw["route"]
    if not isinstance(route, str) or not _ROUTE.match(route):
        raise CatalogError(f"{where} : route invalide {route!r}")
    if route != f"/{module}" and not route.startswith(f"/{module}/"):
        raise CatalogError(f"{where} : la route {route!r} doit commencer par /{module}")
    return NavItem(route=route, labels=_labels(raw["label"], f"{where}.navigation[{route}]"))


def _check_cross_references(entries: list[CatalogEntry]) -> None:
    names = [e.name for e in entries]
    duplicates = sorted({n for n in names if names.count(n) > 1})
    if duplicates:
        raise CatalogError(f"identifiants en double : {duplicates}")
    owners: dict[str, str] = {}
    routes: dict[str, str] = {}
    for e in entries:
        for perm in e.permissions:
            if perm in owners:
                raise CatalogError(f"permission {perm!r} déclarée par {owners[perm]} et {e.name}")
            owners[perm] = e.name
        for item in e.navigation:
            if item.route in routes:
                raise CatalogError(f"route {item.route!r} déclarée par {routes[item.route]} et {e.name}")
            routes[item.route] = e.name
        for dep in e.depends:
            if dep == e.name:
                raise CatalogError(f"module {e.name!r} : dépend de lui-même")
            if dep not in names:
                raise CatalogError(f"module {e.name!r} : dépendance inconnue {dep!r}")
    by_name = {e.name: e for e in entries}
    state: dict[str, int] = {}  # 1 = en cours de visite, 2 = terminé

    def visit(name: str, trail: tuple[str, ...]) -> None:
        if state.get(name) == 2:
            return
        if state.get(name) == 1:
            raise CatalogError(f"dépendances circulaires : {' -> '.join((*trail, name))}")
        state[name] = 1
        for dep in by_name[name].depends:
            visit(dep, (*trail, name))
        state[name] = 2

    for name in names:
        visit(name, ())


def parse_catalog(data: Any) -> list[CatalogEntry]:
    """Valide le contenu JSON du catalogue et retourne ses entrées (ordre du fichier)."""
    if not isinstance(data, dict) or not isinstance(data.get("modules"), list):
        raise CatalogError("le catalogue doit être un objet avec une liste « modules »")
    entries = [_parse_entry(raw, i) for i, raw in enumerate(data["modules"])]
    _check_cross_references(entries)
    return entries


def load_catalog(path: Path | None = None) -> list[CatalogEntry]:
    """Lit et valide le catalogue (par défaut ``data/modules_catalog.json``)."""
    target = path or DEFAULT_CATALOG_PATH
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CatalogError(f"catalogue illisible ({target}) : {exc}") from exc
    return parse_catalog(data)


def load_modules(entries: list[CatalogEntry], logger: logging.Logger | None = None) -> LoadResult:
    log = logger or logging.getLogger("vorpal.plateforme")
    result = LoadResult()
    for entry in entries:
        if entry.is_archived:
            result.skipped[entry.name] = "archivé"
            continue
        try:
            cls = getattr(importlib.import_module(entry.module_path), entry.class_name)
        except (ImportError, AttributeError) as exc:
            log.warning("Module %s indisponible : %s", entry.name, exc)
            result.skipped[entry.name] = f"indisponible : {exc}"
            continue
        if not (isinstance(cls, type) and issubclass(cls, BaseModule)):
            result.skipped[entry.name] = "classe invalide (BaseModule attendu)"
            continue
        result.loaded[entry.name] = cls
    return result


def describe_modules(entries: list[CatalogEntry], result: LoadResult) -> list[ModuleStatus]:
    """État de chaque module du catalogue : disponible, absent, archivé ou invalide."""
    statuses: list[ModuleStatus] = []
    for e in entries:
        reason = result.skipped.get(e.name, "")
        state: ModuleAvailability
        if e.name in result.loaded:
            state = "available"
        elif reason == "archivé":
            state = "archived"
        elif reason.startswith("indisponible"):
            state = "absent"
        else:
            state = "invalid"
        statuses.append(ModuleStatus(e.name, e.maturity, state, reason))
    return statuses


def manifest_mismatches(entries: list[CatalogEntry], result: LoadResult) -> list[str]:
    """Écarts entre le catalogue et le manifeste de chaque module chargé (permissions, dépendances)."""
    problems: list[str] = []
    for e in entries:
        cls = result.loaded.get(e.name)
        if cls is None:
            continue
        manifest = getattr(cls, "manifest", None)
        if manifest is None:
            problems.append(f"{e.name} : la classe n'expose pas de manifeste")
            continue
        if set(manifest.permissions) != set(e.permissions):
            problems.append(
                f"{e.name} : permissions du catalogue {sorted(e.permissions)} "
                f"≠ manifeste {sorted(manifest.permissions)}"
            )
        if set(manifest.depends) != set(e.depends):
            problems.append(
                f"{e.name} : dépendances du catalogue {sorted(e.depends)} "
                f"≠ manifeste {sorted(manifest.depends)}"
            )
    return problems


def navigation(
    entries: list[CatalogEntry],
    result: LoadResult,
    enabled: Collection[str] | None = None,
    min_maturity: Maturity = "beta",
) -> list[NavLink]:
    """Entrées de menu affichables : module chargé, actif pour l'entreprise, assez mûr.

    ``enabled`` : modules activés pour l'entreprise (``None`` = tous). Un module dont une
    dépendance n'est pas chargée ou pas activée n'apparaît pas. L'expérimental est masqué par
    défaut.
    """
    by_name = {e.name: e for e in entries}
    usable: dict[str, bool] = {}

    def is_usable(name: str) -> bool:
        if name not in usable:
            e = by_name[name]
            usable[name] = (
                name in result.loaded
                and not e.is_archived
                and (enabled is None or name in enabled)
                and all(is_usable(dep) for dep in e.depends)
            )
        return usable[name]

    threshold = MATURITY_RANK[min_maturity]
    return [
        NavLink(e.name, item.route, dict(item.labels))
        for e in entries
        if MATURITY_RANK[e.maturity] >= threshold and is_usable(e.name)
        for item in e.navigation
    ]
