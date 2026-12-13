#!/usr/bin/env python3
"""Exporte l'OpenAPI COMPLÈTE (routeurs compris) vers web/openapi/openapi.full.json (brique E1).

``scripts/export_openapi.py`` (D1) n'est pas modifié : son instantané ne décrit que les sondes.
Ce script n'ouvre aucune ressource (aucune base, aucun secret) : il monte les routeurs sur
``create_app`` uniquement pour lire le contrat. Les routeurs de ``api/routes`` et ``api/modules``
sont ceux de ``bootstrap.discover_routers`` (même liste que l'application réelle).

Usage, depuis la racine du dépôt (venv Python activé) :
    python web/tools/export_openapi_front.py            # écrit le fichier
    python web/tools/export_openapi_front.py --check    # code 1 si le fichier est périmé
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUTPUT = ROOT / "web" / "openapi" / "openapi.full.json"


def render() -> str:
    sys.path.insert(0, str(ROOT))
    from vorpal.plateforme.api import changes
    from vorpal.plateforme.api.app import create_app
    from vorpal.plateforme.api.bootstrap import discover_routers
    from vorpal.plateforme.api.routes import auth
    from vorpal.plateforme.settings import ApiSettings

    # Mêmes routeurs que l'application réelle : ceux de la composition (D2) plus ceux découverts (E2).
    routers = [auth.router, changes.router, *discover_routers()]
    schema = create_app(ApiSettings(), routers=routers).openapi()
    return json.dumps(schema, indent=2, ensure_ascii=False, sort_keys=True) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="vérifie sans écrire")
    args = parser.parse_args(argv)
    content = render()
    if args.check:
        current = OUTPUT.read_text(encoding="utf-8") if OUTPUT.exists() else None
        if current != content:
            print(f"{OUTPUT.relative_to(ROOT)} est périmé : python web/tools/export_openapi_front.py")
            return 1
        print(f"{OUTPUT.relative_to(ROOT)} à jour.")
        return 0
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(content, encoding="utf-8")
    print(f"Écrit : {OUTPUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
