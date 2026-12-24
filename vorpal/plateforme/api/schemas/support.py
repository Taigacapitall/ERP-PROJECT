"""Réponses C5 « accès de support »."""

from __future__ import annotations

from vorpal.plateforme.api.schemas.base import IsoDateTimeUtc, ResponseModel


class SupportGrantOut(ResponseModel):
    id: str
    beneficiaire: str  # courriel de l'opérateur Vorpal
    accorde_par: str  # courriel de la personne qui a accordé
    motif: str | None
    ecriture: bool
    debut_le: IsoDateTimeUtc
    fin_le: IsoDateTimeUtc
    revoque_le: IsoDateTimeUtc | None
    actif: bool  # ni révoqué, ni échu, support autorisé


class SupportOperatorOut(ResponseModel):
    email: str
    nom: str


class SupportOut(ResponseModel):
    autorise: bool
    duree_max_secondes: int
    operateurs: list[SupportOperatorOut]
    octrois: list[SupportGrantOut]  # les 100 plus récents
