"""Réponse D6 « profil de l'entreprise » (``/company``) : décrit ``routes/company.py::_json``."""

from __future__ import annotations

from vorpal.plateforme.api.schemas.base import EtagStr, IsoDateTimeUtc, ResponseModel


class CompanyProfileOut(ResponseModel):
    id: str
    slug: str
    nom: str
    statut: str
    nif: str | None
    rccm: str | None
    adresse: str | None
    version: int
    etag: EtagStr
    updated_at: IsoDateTimeUtc
