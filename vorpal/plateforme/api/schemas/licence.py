"""Réponse J6 : ``GET /licence``."""

from __future__ import annotations

from vorpal.plateforme.api.schemas.base import IsoDateTimeUtc, ResponseModel


class LicenceOut(ResponseModel):
    jeton: str


class DeviceOut(ResponseModel):
    appareil: str
    utilisateurs: list[str]
    revoque_le: IsoDateTimeUtc | None


class DeviceList(ResponseModel):
    items: list[DeviceOut]


class DeviceRevokedOut(ResponseModel):
    appareil: str
    revoque: bool
