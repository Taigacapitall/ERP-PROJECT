"""Catalogue des modules (brique C1) : validation, chargement, maturité et navigation."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from vorpal.core.context import AppContext
from vorpal.core.module import BaseModule, ModuleManifest
from vorpal.plateforme import catalog
from vorpal.plateforme.catalog import (
    CatalogEntry,
    CatalogError,
    LoadResult,
    NavItem,
    describe_modules,
    load_catalog,
    load_modules,
    manifest_mismatches,
    navigation,
    parse_catalog,
)

LABEL = {"fr": "Libellé", "en": "Label"}


def raw_entry(name: str, **overrides: Any) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "id": name,
        "label": LABEL,
        "class": f"vorpal.modules.{name}.module:{name.capitalize()}Module",
        "maturity": "beta",
        "depends": [],
        "permissions": [f"{name}.view"],
        "navigation": [{"route": f"/{name}/liste", "label": LABEL}],
    }
    entry.update(overrides)
    return entry


def catalog_of(*entries: dict[str, Any]) -> dict[str, Any]:
    return {"modules": list(entries)}


class DummyModule(BaseModule):
    manifest = ModuleManifest(name="dummy", version="0", permissions=["a.view"])

    def install(self, ctx: AppContext) -> None: ...

    def start(self, ctx: AppContext) -> None: ...

    def stop(self) -> None: ...

    def healthcheck(self) -> bool:
        return True


def make_entries() -> list[CatalogEntry]:
    return parse_catalog(
        catalog_of(
            raw_entry("a"),
            raw_entry("b", maturity="experimental"),
            raw_entry("c", depends=["a"]),
            raw_entry("d", maturity="archived", navigation=[]),
        )
    )


# --- Fichier fourni --------------------------------------------------------------------------


def test_default_catalog_is_valid_and_complete() -> None:
    entries = load_catalog()
    names = [e.name for e in entries]
    assert names == ["ventes", "achats", "stock", "tresorerie", "comptabilite", "dgi", "comptabilite_odoo"]
    for e in entries:
        assert set(e.labels) == {"fr", "en"}


def test_native_accounting_is_in_the_catalog_and_odoo_is_archived() -> None:
    by_name = {e.name: e for e in load_catalog()}
    assert by_name["comptabilite"].maturity == "beta"
    assert not by_name["comptabilite"].is_archived
    odoo = by_name["comptabilite_odoo"]
    assert odoo.maturity == "archived"
    assert odoo.is_archived
    assert odoo.navigation == ()


def test_archived_module_is_never_imported(monkeypatch: pytest.MonkeyPatch) -> None:
    imported: list[str] = []
    real_import = catalog.importlib.import_module

    def spy(name: str, package: str | None = None) -> object:
        imported.append(name)
        return real_import(name, package)

    monkeypatch.setattr(catalog.importlib, "import_module", spy)
    odoo = [e for e in load_catalog() if e.name == "comptabilite_odoo"]
    result = load_modules(odoo)
    assert result.loaded == {}
    assert result.skipped == {"comptabilite_odoo": "archivé"}
    assert imported == []


def test_default_catalog_only_exposes_implemented_modules_navigation() -> None:
    entries = load_catalog()
    everything = LoadResult(loaded=dict.fromkeys((e.name for e in entries), DummyModule))
    links = navigation(entries, everything, min_maturity="experimental")
    assert {link.module for link in links} == {"ventes", "achats", "stock", "tresorerie", "comptabilite", "dgi"}
    assert [link.route for link in links][:2] == ["/ventes/clients", "/ventes/devis"]


def test_real_modules_match_their_catalog_entries() -> None:
    entries = load_catalog()
    result = load_modules(entries)
    assert sorted(result.loaded) == ["achats", "comptabilite", "dgi", "stock", "tresorerie", "ventes"]
    assert result.skipped == {"comptabilite_odoo": "archivé"}
    assert manifest_mismatches(entries, result) == []


def test_every_manifest_permission_is_in_the_catalog() -> None:
    entries = {e.name: e for e in load_catalog()}
    for name, cls in load_modules(list(entries.values())).loaded.items():
        assert set(cls.manifest.permissions) == set(entries[name].permissions)


# --- Validation ------------------------------------------------------------------------------


def test_valid_catalog_parses_and_keeps_order() -> None:
    entries = make_entries()
    assert [e.name for e in entries] == ["a", "b", "c", "d"]
    assert entries[0].module_path == "vorpal.modules.a.module"
    assert entries[0].class_name == "AModule"
    assert entries[0].navigation == (NavItem("/a/liste", LABEL),)
    assert entries[3].status == "archived"


def mutate(**changes: Any) -> dict[str, Any]:
    return catalog_of(raw_entry("a", **changes))


@pytest.mark.parametrize(
    ("data", "fragment"),
    [
        ([], "objet"),
        ({"modules": "x"}, "objet"),
        (catalog_of(raw_entry("a"), raw_entry("a")), "en double"),
        (catalog_of("pas un objet"), "objet attendu"),
        (mutate(id="A!"), "identifiant invalide"),
        (mutate(maturity="alpha"), "maturité inconnue"),
        (mutate(**{"class": "sans_deux_points"}), "class"),
        (mutate(inconnue=1), "clés inconnues"),
        (mutate(label={"fr": "Seulement"}), "libellé manquant pour en"),
        (mutate(label={"fr": " ", "en": "x"}), "libellé manquant pour fr"),
        (mutate(permissions=["PasValide"]), "permission invalide"),
        (mutate(permissions=["a.view", "a.view"]), "permission en double"),
        (mutate(permissions="a.view"), "liste de chaînes"),
        (mutate(navigation=[{"route": "/autre/x", "label": LABEL}]), "doit commencer par /a"),
        (mutate(navigation=[{"route": "pas-de-slash", "label": LABEL}]), "route invalide"),
        (mutate(navigation=[{"route": "/a/x"}]), "navigation"),
        (mutate(depends=["a"]), "dépend de lui-même"),
        (mutate(depends=["inconnu"]), "dépendance inconnue"),
        (mutate(maturity="archived"), "archivé"),
    ],
)
def test_invalid_catalog_is_rejected(data: Any, fragment: str) -> None:
    with pytest.raises(CatalogError) as excinfo:
        parse_catalog(copy.deepcopy(data))
    assert fragment in str(excinfo.value)


def test_permission_shared_between_modules_is_rejected() -> None:
    data = catalog_of(
        raw_entry("a", permissions=["x.view"]), raw_entry("b", permissions=["x.view"])
    )
    with pytest.raises(CatalogError, match="déclarée par a et b"):
        parse_catalog(data)


def test_route_declared_twice_is_rejected() -> None:
    nav = [{"route": "/a/liste", "label": LABEL}, {"route": "/a/liste", "label": LABEL}]
    with pytest.raises(CatalogError, match="route '/a/liste' déclarée par a et a"):
        parse_catalog(catalog_of(raw_entry("a", navigation=nav)))


def test_circular_dependencies_are_rejected() -> None:
    data = catalog_of(
        raw_entry("a", depends=["b"]), raw_entry("b", depends=["c"]), raw_entry("c", depends=["a"])
    )
    with pytest.raises(CatalogError, match="circulaires"):
        parse_catalog(data)


def test_load_catalog_reports_unreadable_files(tmp_path: Path) -> None:
    with pytest.raises(CatalogError, match="illisible"):
        load_catalog(tmp_path / "absent.json")
    broken = tmp_path / "casse.json"
    broken.write_text("{pas du json", encoding="utf-8")
    with pytest.raises(CatalogError, match="illisible"):
        load_catalog(broken)


def test_load_catalog_reads_a_custom_file(tmp_path: Path) -> None:
    path = tmp_path / "catalogue.json"
    path.write_text(json.dumps(catalog_of(raw_entry("a"))), encoding="utf-8")
    assert [e.name for e in load_catalog(path)] == ["a"]


# --- États et navigation ---------------------------------------------------------------------


def test_describe_modules_distinguishes_states() -> None:
    entries = [*make_entries(), CatalogEntry("faux", "logging", "Logger")]
    described = describe_modules(entries, load_modules(entries))
    states = {s.name: s.state for s in described}
    assert states == {"a": "absent", "b": "absent", "c": "absent", "d": "archived", "faux": "invalid"}
    assert not any(s.operational for s in described)


def test_loaded_module_is_available() -> None:
    entries = make_entries()
    result = LoadResult(loaded={"a": DummyModule}, skipped={"b": "indisponible : x", "d": "archivé"})
    states = {s.name: s for s in describe_modules(entries, result)}
    assert states["a"].state == "available"
    assert states["a"].operational
    assert states["b"].state == "absent"
    assert not states["b"].operational


def test_navigation_skips_absent_and_archived_modules() -> None:
    entries = make_entries()
    result = LoadResult(loaded={"a": DummyModule}, skipped={"b": "indisponible : x", "d": "archivé"})
    assert [(n.module, n.route) for n in navigation(entries, result)] == [("a", "/a/liste")]


def test_navigation_hides_experimental_by_default() -> None:
    entries = make_entries()
    result = LoadResult(loaded={"a": DummyModule, "b": DummyModule})
    assert [n.module for n in navigation(entries, result)] == ["a"]
    shown = navigation(entries, result, min_maturity="experimental")
    assert [n.module for n in shown] == ["a", "b"]


def test_navigation_never_shows_an_archived_module_even_if_loaded() -> None:
    entries = [
        CatalogEntry(
            "x",
            "m",
            "C",
            status="archived",
            maturity="stable",
            navigation=(NavItem("/x/y", LABEL),),
        )
    ]
    assert navigation(entries, LoadResult(loaded={"x": DummyModule})) == []


def test_navigation_follows_company_activation() -> None:
    entries = make_entries()
    result = LoadResult(loaded={"a": DummyModule, "c": DummyModule})
    assert [n.module for n in navigation(entries, result, enabled={"a", "c"})] == ["a", "c"]
    assert [n.module for n in navigation(entries, result, enabled={"c"})] == []
    assert navigation(entries, result, enabled=set()) == []


def test_navigation_hides_a_module_whose_dependency_is_missing() -> None:
    entries = make_entries()
    only_c = LoadResult(loaded={"c": DummyModule}, skipped={"a": "indisponible : x"})
    assert navigation(entries, only_c) == []


def test_navigation_labels_are_bilingual_copies() -> None:
    entries = make_entries()
    link = navigation(entries, LoadResult(loaded={"a": DummyModule}))[0]
    assert link.labels == LABEL
    link.labels["fr"] = "modifié"
    assert entries[0].navigation[0].labels["fr"] == "Libellé"


def test_manifest_mismatches_reports_differences() -> None:
    entries = make_entries()
    result = LoadResult(loaded={"a": DummyModule})
    assert manifest_mismatches(entries, result) == []  # DummyModule déclare a.view, comme a

    class Other(DummyModule):
        manifest = ModuleManifest(
            name="a", version="0", permissions=["a.view", "a.extra"], depends=["z"]
        )

    problems = manifest_mismatches(entries, LoadResult(loaded={"a": Other}))
    assert len(problems) == 2
    assert "permissions" in problems[0]
    assert "dépendances" in problems[1]
