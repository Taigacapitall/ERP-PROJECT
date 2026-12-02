#!/usr/bin/env python3
"""Exporte le schéma OpenAPI de l'API vers docs/api/openapi.json (brique D1).

Usage, depuis la racine du dépôt :
    python scripts/export_openapi.py            # écrit docs/api/openapi.json
    python scripts/export_openapi.py --check    # échoue (code 1) si le fichier est périmé

Le fichier est GÉNÉRÉ (ne pas le modifier à la main) et versionné : toute modification du contrat
d'API apparaît dans la revue. Il alimente le client TypeScript (brique E1, openapi-typescript).
Génération déterministe : l'application est créée avec les réglages par défaut (pas
d'environnement lu), clés triées.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "docs" / "api" / "openapi.json"


def render() -> str:
    from vorpal.plateforme.api.app import create_app
    from vorpal.plateforme.settings import ApiSettings

    schema = create_app(ApiSettings()).openapi()
    return json.dumps(schema, indent=2, ensure_ascii=False, sort_keys=True) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="vérifie sans écrire")
    args = parser.parse_args(argv)
    content = render()
    if args.check:
        current = OUTPUT.read_text(encoding="utf-8") if OUTPUT.exists() else None
        if current != content:
            print(f"{OUTPUT.relative_to(ROOT)} est périmé : python scripts/export_openapi.py")
            return 1
        print(f"{OUTPUT.relative_to(ROOT)} à jour.")
        return 0
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(content, encoding="utf-8")
    print(f"Écrit : {OUTPUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
