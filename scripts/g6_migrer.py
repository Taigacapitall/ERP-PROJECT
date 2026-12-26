#!/usr/bin/env python3
"""Monte la base de contrôle à la dernière version (brique G6). Idempotent.

python scripts/g6_migrer.py            # monte, puis affiche la révision
python scripts/g6_migrer.py --revision # affiche seulement la révision
"""

from __future__ import annotations

import os
import sys

from sqlalchemy import create_engine

from vorpal.plateforme.api.bootstrap import (
    CONTROL_URL_VARIABLE,
    normalize_database_url,
    require_setting,
)
from vorpal.plateforme.control import migrate


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    engine = create_engine(
        normalize_database_url(require_setting(os.environ, CONTROL_URL_VARIABLE))
    )
    try:
        if "--revision" not in args:
            migrate.upgrade(engine)
        print(f"base de contrôle : révision {migrate.current_revision(engine)}")
    finally:
        engine.dispose()
    return 0


if __name__ == "__main__":
    sys.exit(main())
