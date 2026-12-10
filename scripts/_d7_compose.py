"""Composition commune des scripts d'exploitation D7 (connexion au plan de contrôle et aux bases).

Clés maîtres : ``KeyRing.from_environment()`` (``VORPAL_MASTER_KEY``, ``VORPAL_MASTER_KEY_PREVIOUS`` ou
``VORPAL_MASTER_KEY_FILE``), comme le runtime. Mot de passe du rôle de chaque entreprise : déchiffré avec le même
contexte que le provisionnement (``credentials_context``). La logique métier est dans ``tenancy/changes_ops.py``.
"""

from __future__ import annotations

import os
from collections.abc import Callable

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine

from vorpal.plateforme.security.secrets import KeyRing, SecretBox
from vorpal.plateforme.tenancy.changes_ops import TenantRef
from vorpal.plateforme.tenancy.runtime import credentials_context
from vorpal.plateforme.tenancy.strategy import PostgresDedicatedStrategy


def compose(control_url: str | None, admin_url: str | None) -> tuple[Engine, Callable[[TenantRef], Engine]]:
    control = control_url or os.environ.get("VORPAL_CONTROL_DATABASE_URL")
    admin = admin_url or os.environ.get("VORPAL_ADMIN_DATABASE_URL")
    if not control or not admin:
        raise SystemExit(
            "URL du plan de contrôle (--control-url / VORPAL_CONTROL_DATABASE_URL) et URL d'administration "
            "(--admin-url / VORPAL_ADMIN_DATABASE_URL) requises."
        )
    box = SecretBox(KeyRing.from_environment())
    strategy = PostgresDedicatedStrategy(admin)

    def open_engine(ref: TenantRef) -> Engine:
        assert ref.nom_base is not None and ref.token is not None  # garanti par changes_ops._usable
        password = box.decrypt_text(ref.token, credentials_context(ref.entreprise_id))
        return strategy.connect(ref.nom_base, password)

    return create_engine(control), open_engine
