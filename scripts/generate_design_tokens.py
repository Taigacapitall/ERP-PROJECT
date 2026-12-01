"""Génère web/src/design/tokens.css à partir de docs/design/tokens.json (brique E0).

Usage, depuis la racine du dépôt :
    python scripts/generate_design_tokens.py            # écrit tokens.css
    python scripts/generate_design_tokens.py --check    # échoue (code 1) si tokens.css est périmé
    python scripts/generate_design_tokens.py --contrasts  # affiche le ratio WCAG de chaque paire

Le fichier CSS est GÉNÉRÉ : on modifie tokens.json, jamais tokens.css à la main.
Le module sert aussi aux tests (tests/plateforme/test_design_tokens.py) : bibliothèque standard seule.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
TOKENS_JSON = ROOT / "docs" / "design" / "tokens.json"
TOKENS_CSS = ROOT / "web" / "src" / "design" / "tokens.css"

# Seuils WCAG 2.x minimaux par type de paire : tokens.json ne peut pas les assouplir.
WCAG_FLOORS: dict[str, float] = {
    "texte": 4.5,  # 1.4.3 (AA), texte courant
    "grand-texte": 3.0,  # 1.4.3, texte >= 24 px ou >= 18,66 px gras
    "interface": 3.0,  # 1.4.11, bordures de champs, icônes, focus
    "decoratif": 1.0,  # filets : jamais seuls porteurs d'une information
}
GENERIC_FAMILIES = {"serif", "sans-serif", "monospace", "cursive", "fantasy", "system-ui"}
RGB = tuple[float, float, float]


class TokenError(ValueError):
    """tokens.json est incohérent."""


def load_tokens(path: Path = TOKENS_JSON) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return data


# ----------------------------------------------------------------------------- couleurs
def hex_to_rgb(value: str) -> RGB:
    h = value.lstrip("#")
    if len(h) != 6:
        raise TokenError(f"couleur hexadécimale invalide : {value!r}")
    return (float(int(h[0:2], 16)), float(int(h[2:4], 16)), float(int(h[4:6], 16)))


def _linear(channel: float) -> float:
    c = channel / 255
    return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4


def luminance(rgb: RGB) -> float:
    r, g, b = (_linear(c) for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast_ratio(first: RGB, second: RGB) -> float:
    high, low = sorted((luminance(first), luminance(second)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def blend(foreground: RGB, alpha: float, background: RGB) -> RGB:
    """Couleur obtenue en posant `foreground` (opacité `alpha`) sur `background`."""
    return (
        foreground[0] * alpha + background[0] * (1 - alpha),
        foreground[1] * alpha + background[1] * (1 - alpha),
        foreground[2] * alpha + background[2] * (1 - alpha),
    )


def resolve(tokens: dict[str, Any], ref: str) -> RGB:
    """Résout « clair.legende » ou « sombre.verre » en couleur opaque."""
    theme, _, role = ref.partition(".")
    palette = tokens["palette"]
    if role == "verre":
        if theme != "sombre":
            raise TokenError("le verre n'existe que sur les écrans sombres")
        glass = tokens["verre"]
        return blend(
            hex_to_rgb(palette[glass["base"]]["hex"]),
            float(glass["remplissage-alpha"]),
            hex_to_rgb(palette[glass["sur"]]["hex"]),
        )
    try:
        key = tokens["semantique"][theme][role]
        return hex_to_rgb(palette[key]["hex"])
    except KeyError as exc:
        raise TokenError(f"jeton inconnu : {ref!r}") from exc


def evaluate_pairs(tokens: dict[str, Any]) -> list[dict[str, Any]]:
    """Ratio WCAG de chaque paire déclarée, avec le verdict par rapport à `min`."""
    results = []
    for pair in tokens["paires_contraste"]:
        ratio = contrast_ratio(resolve(tokens, pair["fg"]), resolve(tokens, pair["bg"]))
        results.append({**pair, "ratio": ratio, "ok": ratio >= float(pair["min"])})
    return results


# ----------------------------------------------------------------------------- rendu CSS
def _family(names: list[str]) -> str:
    return ", ".join(n if n in GENERIC_FAMILIES else f'"{n}"' for n in names)


def _num(value: float) -> str:
    return f"{value:g}"


def _rgba(rgb: RGB, alpha: float) -> str:
    return f"rgba({round(rgb[0])}, {round(rgb[1])}, {round(rgb[2])}, {_num(alpha)})"


def render_css(tokens: dict[str, Any]) -> str:
    palette = tokens["palette"]
    out: list[str] = [
        "/* GÉNÉRÉ par scripts/generate_design_tokens.py depuis docs/design/tokens.json.",
        "   Ne pas modifier à la main : changer tokens.json puis relancer le script. */",
        "",
    ]

    for key in ("titre", "corps"):
        font = tokens["polices"][key]
        for item in font["fichiers"]:
            out += [
                "@font-face {",
                f'  font-family: "{font["famille"]}";',
                "  font-style: normal;",
                f"  font-weight: {item['poids']};",
                "  font-display: swap;",
                f'  src: url("./{item["fichier"]}") format("woff2");',
                "}",
            ]
    out.append("")

    out.append(":root {")
    for name, color in palette.items():
        out.append(f"  --color-{name}: {color['hex'].upper()};")
    for key in ("titre", "corps"):
        font = tokens["polices"][key]
        out.append(f"  --font-{key}: {_family([font['famille'], *font['repli']])};")
    for name, px in tokens["rayons"].items():
        out.append(f"  --radius-{name}: {px}px;")
    base = int(tokens["espacement"]["base"])
    out.append(f"  --space-base: {base}px;")
    for step in tokens["espacement"]["echelle"]:
        out.append(f"  --space-{step}: {step * base}px;")
    for name, value in tokens["ombres"].items():
        out.append(f"  --shadow-{name}: {value};")
    out.append(f"  --motion-duree: {tokens['mouvement']['duree-ms']}ms;")
    out.append(f"  --motion-courbe: {tokens['mouvement']['courbe']};")
    out.append(f"  --focus-epaisseur: {tokens['focus']['epaisseur-px']}px;")
    out.append(f"  --focus-decalage: {tokens['focus']['decalage-px']}px;")

    glass = tokens["verre"]
    white = hex_to_rgb(palette[glass["base"]]["hex"])
    out.append(f"  --glass-flou: {glass['flou-px']}px;")
    out.append(f"  --glass-remplissage: {_rgba(white, float(glass['remplissage-alpha']))};")
    out.append(f"  --glass-bordure: {_rgba(white, float(glass['bordure-alpha']))};")

    for name, style in tokens["typographie"].items():
        prefix = f"--text-{name}"
        out.append(f"  {prefix}-font: var(--font-{style['police']});")
        out.append(f"  {prefix}-weight: {style['poids']};")
        out.append(f"  {prefix}-size: {style['taille-px']}px;")
        out.append(f"  {prefix}-line: {style['interligne-px']}px;")
        if "interlettrage-em" in style:
            out.append(f"  {prefix}-tracking: {_num(style['interlettrage-em'])}em;")
        if "casse" in style:
            out.append(f"  {prefix}-case: {style['casse']};")
        if "chiffres" in style:
            out.append(f"  {prefix}-numeric: {style['chiffres']};")
        if "alignement" in style:
            out.append(f"  {prefix}-align: {style['alignement']};")

    for name, state in tokens["etats"].items():
        out.append(f"  --state-{name}-fond: var(--color-{state['fond']});")
        out.append(f"  --state-{name}-texte: var(--color-{state['texte']});")
        border = state["bordure"]
        if border == "none":
            out.append(f"  --state-{name}-bordure: 0 none transparent;")
        else:
            kind, color = border.split(" ")
            out.append(f"  --state-{name}-bordure: 1px {kind} var(--color-{color});")
        if "prefixe" in state:
            out.append(f'  --state-{name}-prefixe: "{state["prefixe"]}";')
    out.append("}")
    out.append("")

    for theme, roles in tokens["semantique"].items():
        selector = ':root, [data-theme="clair"]' if theme == "clair" else f'[data-theme="{theme}"]'
        out.append(f"{selector} {{")
        for role, key in roles.items():
            out.append(f"  --t-{role}: var(--color-{key});")
        if theme == "sombre":
            out.append("  --t-verre: var(--glass-remplissage);")
            out.append("  --t-verre-bordure: var(--glass-bordure);")
        out.append("}")
        out.append("")

    return "\n".join(out).rstrip("\n") + "\n"


# ----------------------------------------------------------------------------- commande
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("--check", action="store_true", help="échoue si tokens.css est périmé")
    parser.add_argument("--contrasts", action="store_true", help="affiche les ratios WCAG")
    args = parser.parse_args(argv)

    tokens = load_tokens()
    if args.contrasts:
        failed = 0
        for item in evaluate_pairs(tokens):
            verdict = "ok " if item["ok"] else "ÉCHEC"
            failed += 0 if item["ok"] else 1
            print(
                f"{verdict} {item['ratio']:6.2f}:1  (min {item['min']})  "
                f"{item['fg']} sur {item['bg']}  - {item['usage']}"
            )
        return 1 if failed else 0

    css = render_css(tokens)
    if args.check:
        current = TOKENS_CSS.read_text(encoding="utf-8") if TOKENS_CSS.exists() else ""
        if current != css:
            print(
                "tokens.css est périmé : lancer `python scripts/generate_design_tokens.py`.",
                file=sys.stderr,
            )
            return 1
        print("tokens.css est à jour.")
        return 0

    TOKENS_CSS.parent.mkdir(parents=True, exist_ok=True)
    TOKENS_CSS.write_text(css, encoding="utf-8")
    print(f"écrit : {TOKENS_CSS.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
