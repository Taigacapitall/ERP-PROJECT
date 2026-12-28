"""Contrat de réponse du tableau de bord (F3)."""

from __future__ import annotations

from typing import Literal

from vorpal.plateforme.api.schemas.base import (
    CurrencyCode,
    DecimalStr,
    IsoDate,
    IsoDateTimeUtc,
    ResponseModel,
)

PeriodCode = Literal["jour", "semaine", "mois", "annee"]
StateCode = Literal["disponible", "en_calcul", "non_disponible"]
BucketCode = Literal["non_echu", "1_30", "31_60", "61_90", "plus_90"]


class PeriodOut(ResponseModel):
    code: PeriodCode
    du: IsoDate
    au: IsoDate


class AgingOut(ResponseModel):
    code: BucketCode
    montant: DecimalStr
    nombre: int


class ReceivablesOut(ResponseModel):
    total: DecimalStr
    echu: DecimalStr
    nombre: int
    tranches: list[AgingOut]


class MonthOut(ResponseModel):
    mois: str
    ca_net_ht: DecimalStr


class SalesTotalsOut(ResponseModel):
    devise: CurrencyCode
    ca_ht: DecimalStr
    ca_ttc: DecimalStr
    avoirs_ht: DecimalStr
    avoirs_ttc: DecimalStr
    ca_net_ht: DecimalStr
    ca_net_ttc: DecimalStr
    encaissements: DecimalStr
    nombre_factures: int
    nombre_avoirs: int
    nombre_paiements: int
    creances: ReceivablesOut
    mensuel: list[MonthOut]


class SalesOut(ResponseModel):
    etat: StateCode
    mis_a_jour_le: IsoDateTimeUtc | None
    a_jour: bool
    incomplet: bool
    en_erreur: bool
    devises: list[SalesTotalsOut]


class DashboardOut(ResponseModel):
    entreprise: str
    periode: PeriodOut
    #: ``null`` : le rôle n'a pas le droit de consulter les ventes.
    ventes: SalesOut | None
