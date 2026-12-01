"""Brique E0 : jetons de design (docs/design/tokens.json) et tokens.css généré.

Ces tests verrouillent la charte (palette sans couleur ajoutée, rayons, typographie, effets) et
vérifient le contraste WCAG de CHAQUE paire de jetons déclarée. Ils ne dépendent ni de SQLAlchemy
ni de PostgreSQL.
"""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "generate_design_tokens.py"


def load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("generate_design_tokens", SCRIPT)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


gen = load_script()
TOKENS: dict[str, Any] = gen.load_tokens()
PAIRS: list[dict[str, Any]] = TOKENS["paires_contraste"]

# Palette imposée par la charte (cahier §6.2) : ni plus, ni moins.
CHARTE = {
    "noir-vorpal": "#111111",
    "graphite": "#2B2B2B",
    "noir-75": "#4A4A4A",
    "gris-acier": "#6E6E6E",
    "gris-perle": "#BFBFBF",
    "gris-brume": "#F1F1F1",
    "blanc": "#FFFFFF",
}


def pair_id(pair: dict[str, Any]) -> str:
    return f"{pair['fg']}-sur-{pair['bg']}"


# ----------------------------------------------------------------------------- palette
def test_palette_est_exactement_celle_de_la_charte() -> None:
    palette = {name: c["hex"].upper() for name, c in TOKENS["palette"].items()}
    assert palette == CHARTE


def test_aucune_couleur_hors_palette_dans_tokens_json() -> None:
    texte = (ROOT / "docs" / "design" / "tokens.json").read_text(encoding="utf-8")
    trouvees = {h.upper() for h in re.findall(r"#[0-9A-Fa-f]{6}\b", texte)}
    assert trouvees == set(CHARTE.values())
    assert "rouge" not in texte.lower()  # décision de Josh : on respecte la charte


def test_references_semantiques_pointent_vers_la_palette() -> None:
    for theme, roles in TOKENS["semantique"].items():
        for role, key in roles.items():
            assert key in TOKENS["palette"], f"{theme}.{role} -> {key} inconnu"


# ----------------------------------------------------------------------------- contrastes
def test_calcul_wcag_sur_valeurs_connues() -> None:
    black, white = gen.hex_to_rgb("#000000"), gen.hex_to_rgb("#FFFFFF")
    assert gen.contrast_ratio(black, white) == pytest.approx(21.0)
    assert gen.contrast_ratio(white, white) == pytest.approx(1.0)
    # Ancres de la charte (cahier §6.3).
    noir, blanc, acier = (gen.resolve(TOKENS, r) for r in ("clair.titre", "clair.surface", "clair.legende"))
    assert gen.contrast_ratio(blanc, noir) == pytest.approx(18.9, abs=0.05)
    assert gen.contrast_ratio(blanc, acier) == pytest.approx(5.1, abs=0.05)


@pytest.mark.parametrize("pair", PAIRS, ids=pair_id)
def test_contraste_de_chaque_paire(pair: dict[str, Any]) -> None:
    ratio = gen.contrast_ratio(gen.resolve(TOKENS, pair["fg"]), gen.resolve(TOKENS, pair["bg"]))
    assert ratio >= float(pair["min"]), f"{pair_id(pair)} : {ratio:.2f}:1 < {pair['min']}"


@pytest.mark.parametrize("pair", PAIRS, ids=pair_id)
def test_seuil_declare_jamais_plus_faible_que_wcag(pair: dict[str, Any]) -> None:
    assert pair["type"] in gen.WCAG_FLOORS
    assert float(pair["min"]) >= gen.WCAG_FLOORS[pair["type"]]


@pytest.mark.parametrize("pair", PAIRS, ids=pair_id)
def test_gris_acier_en_texte_exige_12_px_minimum(pair: dict[str, Any]) -> None:
    acier = TOKENS["semantique"]
    refs = [pair["fg"], pair["bg"]]
    uses_acier = any(
        r.split(".")[1] != "verre" and acier[r.split(".")[0]][r.split(".")[1]] == "gris-acier"
        for r in refs
    )
    if pair["type"] == "texte" and uses_acier:
        assert pair.get("taille_min_px", 0) >= 12, "gris acier : texte de 12 px minimum (charte)"


def test_les_filets_sont_les_seuls_elements_decoratifs() -> None:
    decoratifs = [p for p in PAIRS if p["type"] == "decoratif"]
    assert [p["fg"] for p in decoratifs] == ["clair.filet"]


def test_chaque_role_semantique_est_couvert_par_une_paire() -> None:
    utilises = {ref for p in PAIRS for ref in (p["fg"], p["bg"])}
    manquants = [
        f"{theme}.{role}"
        for theme, roles in TOKENS["semantique"].items()
        for role in roles
        if f"{theme}.{role}" not in utilises
    ]
    assert manquants == [], f"rôles sans contrôle de contraste : {manquants}"


# ----------------------------------------------------------------------------- charte
def test_effets_et_formes_de_la_charte() -> None:
    verre = TOKENS["verre"]
    assert verre["flou-px"] == 20
    assert 0.06 <= verre["remplissage-alpha"] <= 0.08
    assert 0.15 <= verre["bordure-alpha"] <= 0.20
    assert TOKENS["rayons"] == {"carte": 14, "champ": 10, "pilule": 9999}
    assert TOKENS["espacement"]["base"] == 4
    assert list(TOKENS["ombres"]) == ["carte"]  # une seule ombre, très légère
    assert TOKENS["mouvement"]["duree-ms"] == 150


def test_typographie_de_la_charte() -> None:
    t = TOKENS["typographie"]
    assert (t["h1"]["poids"], t["h1"]["taille-px"], t["h1"]["interligne-px"]) == (700, 28, 32)
    assert (t["h2"]["poids"], t["h2"]["taille-px"], t["h2"]["interligne-px"]) == (600, 20, 26)
    st = t["sous-titre"]
    assert (st["poids"], st["taille-px"], st["casse"], st["interlettrage-em"]) == (600, 11, "uppercase", 0.1)
    assert (t["corps"]["taille-px"], t["corps"]["interligne-px"]) == (14, 20)
    assert (t["tableau"]["taille-px"], t["tableau"]["interligne-px"]) == (13, 18)
    assert t["tableau"]["chiffres"] == "tabular-nums"
    assert t["chiffres"]["chiffres"] == "tabular-nums" and t["chiffres"]["alignement"] == "right"
    assert t["legende"]["taille-px"] == 12
    assert TOKENS["polices"]["titre"]["famille"] == "Saira"
    assert TOKENS["polices"]["corps"]["famille"] == "Inter"


def test_polices_hebergees_localement() -> None:
    base = ROOT / "web" / "src" / "design"
    for font in TOKENS["polices"].values():
        for item in font["fichiers"]:
            path = base / item["fichier"]
            assert path.is_file(), f"police absente : {path}"
            assert path.read_bytes()[:4] == b"wOF2", f"{path.name} n'est pas un woff2"
    css = (base / "tokens.css").read_text(encoding="utf-8")
    assert "http://" not in css and "https://" not in css  # aucun CDN


def test_etats_par_libelle_et_par_style_pas_par_la_couleur_seule() -> None:
    etats = TOKENS["etats"]
    for nom in ("payee", "emise", "en-retard", "brouillon", "hors-ligne"):
        assert etats[nom]["libelle"] and etats[nom]["style"]
    assert etats["payee"]["fond"] == "noir-vorpal"
    assert etats["emise"]["bordure"].startswith("solid")
    assert etats["en-retard"]["fond"] == "gris-acier" and etats["en-retard"]["prefixe"] == "!"
    assert etats["brouillon"]["bordure"].startswith("dashed")
    assert etats["hors-ligne"]["bordure"].startswith("dashed")
    fonds = {etats[n]["fond"] for n in ("payee", "emise", "en-retard", "brouillon")}
    assert len(fonds) >= 3  # distinguables même sans couleur : fond, contour, pointillé, « ! »


# ----------------------------------------------------------------------------- tokens.css
def test_tokens_css_est_a_jour() -> None:
    attendu = gen.render_css(TOKENS)
    actuel = gen.TOKENS_CSS.read_text(encoding="utf-8")
    assert actuel == attendu, "tokens.css périmé : lancer python scripts/generate_design_tokens.py"
    assert gen.main(["--check"]) == 0


def test_tokens_css_contient_la_palette_et_les_themes() -> None:
    css = gen.TOKENS_CSS.read_text(encoding="utf-8")
    for name, hex_value in CHARTE.items():
        assert f"--color-{name}: {hex_value};" in css
    assert ':root, [data-theme="clair"] {' in css
    assert '[data-theme="sombre"] {' in css
    assert "--glass-flou: 20px;" in css
    assert css.startswith("/* GÉNÉRÉ")


def test_le_verre_n_existe_que_sur_les_ecrans_sombres() -> None:
    with pytest.raises(gen.TokenError):
        gen.resolve(TOKENS, "clair.verre")
    with pytest.raises(gen.TokenError):
        gen.resolve(TOKENS, "clair.inconnu")
