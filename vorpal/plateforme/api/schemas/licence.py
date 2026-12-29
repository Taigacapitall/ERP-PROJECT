"""Réponse J6 : ``GET /licence``."""

from __future__ import annotations

from vorpal.plateforme.api.schemas.base import ResponseModel


class LicenceOut(ResponseModel):
    jeton: str
