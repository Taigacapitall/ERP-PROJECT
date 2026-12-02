#!/usr/bin/env python3
"""Exporte chaque maquette HTML en PDF (une page par maquette) avec Chromium via Playwright.

Prérequis (hors dépendances du dépôt) : pip install playwright && playwright install chromium
Usage (depuis la racine du dépôt) :
  python scripts/export_mockups_pdf.py              # écrit docs/design/maquettes/pdf/*.pdf
  python scripts/export_mockups_pdf.py --png DIR    # écrit aussi des captures PNG (facteur 2) dans DIR
Les PDF sont des livrables relus par Josh : ils ne sont pas régénérés par les tests (rendu dépendant du navigateur).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
DOSSIER = RACINE / "docs" / "design" / "maquettes"
LARGEUR, HAUTEUR = 1280, 905  # px CSS, identiques à @page dans composants.css


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--png", metavar="DIR", help="écrit aussi une capture PNG par page dans DIR")
    args = parser.parse_args(argv)
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("Playwright absent : pip install playwright && playwright install chromium", file=sys.stderr)
        return 2
    pages = sorted(p for p in DOSSIER.glob("0*.html"))
    sortie_pdf = DOSSIER / "pdf"
    sortie_pdf.mkdir(exist_ok=True)
    if args.png:
        Path(args.png).mkdir(parents=True, exist_ok=True)
    with sync_playwright() as pw:
        navigateur = pw.chromium.launch()
        contexte = navigateur.new_context(viewport={"width": LARGEUR, "height": HAUTEUR}, device_scale_factor=2)
        page = contexte.new_page()
        for chemin in pages:
            page.goto(chemin.as_uri())
            page.evaluate("document.fonts.ready")
            page.pdf(
                path=str(sortie_pdf / f"{chemin.stem}.pdf"),
                width=f"{LARGEUR}px", height=f"{HAUTEUR}px", print_background=True, margin={"top": "0", "right": "0", "bottom": "0", "left": "0"},
            )
            if args.png:
                page.screenshot(path=str(Path(args.png) / f"{chemin.stem}.png"))
            print(f"OK {chemin.name}")
        navigateur.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
