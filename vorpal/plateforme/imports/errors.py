"""Refus d'un fichier : un code STABLE, un statut HTTP et un message destiné à l'utilisateur."""

from __future__ import annotations


class ImportRefused(Exception):
    """Fichier refusé. Le message ne cite jamais le nom ni le contenu du fichier."""

    def __init__(self, code: str, detail: str, status: int = 422) -> None:
        super().__init__(detail)
        self.code = code
        self.detail = detail
        self.status = status
