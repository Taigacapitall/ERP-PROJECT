"""Identifiant de la requête en cours, partagé par les intergiciels, les erreurs et les journaux."""

from __future__ import annotations

import uuid
from contextvars import ContextVar

request_id_var: ContextVar[str | None] = ContextVar("vorpal_request_id", default=None)


def new_request_id() -> str:
    return uuid.uuid4().hex


def current_request_id() -> str:
    """Identifiant de la requête en cours (un nouvel identifiant si aucun intergiciel n'en a posé)."""
    return request_id_var.get() or new_request_id()
