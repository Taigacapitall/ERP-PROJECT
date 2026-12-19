"""Briques communes des modèles de réponse (D8) : types scalaires, enveloppe de page, estampille de version.

Règle de ces modèles : ils DÉCRIVENT ce que les routes renvoient, ils ne le fabriquent pas. Les routes
continuent de rendre leur ``JSONResponse`` (convertie par ``encoding.jsonable``) ; les modèles ne servent
qu'à (1) publier le contrat dans l'OpenAPI et (2) être comparés au JSON réel par les tests de contrat
(``tests/plateforme/test_d8_response_contracts.py``). Ils sont STRICTS : un champ de plus ou de moins,
ou un type différent, fait échouer ce test.

Règle R1 : la Plateforme n'importe jamais ``vorpal.modules.*``. Les valeurs d'énumération du domaine sont
donc recopiées en ``Literal`` ; un test de ``tests/`` (qui peut importer les deux côtés) les compare
à l'énumération du domaine.
"""

from __future__ import annotations

from typing import Annotated, Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field


class ResponseModel(BaseModel):
    """Base d'un corps de réponse : aucun champ inconnu (le contrat est exact)."""

    model_config = ConfigDict(extra="forbid")


# -- types scalaires (la forme exacte que ``encoding.jsonable`` produit) ---------------------------
#: Montant ou quantité : chaîne décimale en notation positionnelle, jamais un nombre JSON ni un exposant.
DecimalStr = Annotated[
    str,
    Field(pattern=r"^-?\d+(\.\d+)?$", description="Nombre décimal en chaîne (jamais d'exposant)."),
]
#: Date calendaire ISO 8601.
IsoDate = Annotated[
    str,
    Field(pattern=r"^\d{4}-\d{2}-\d{2}$", json_schema_extra={"format": "date"}),
]
#: Date-heure ISO 8601 en UTC (suffixe ``Z``).
IsoDateTimeUtc = Annotated[
    str,
    Field(
        pattern=r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?Z$",
        json_schema_extra={"format": "date-time"},
    ),
]
#: Étiquette de version forte (valeur de l'en-tête ETag), par exemple ``"v3"``.
EtagStr = Annotated[str, Field(pattern=r'^"v\d+"$', description="Valeur de l'en-tête ETag.")]

#: Devises du Core (``vorpal.core.Currency``) ; comparées au Core par un test.
CurrencyCode = Literal["USD", "CDF"]


class MoneyOut(ResponseModel):
    """Montant d'une devise (``vorpal.core.Money``)."""

    amount: DecimalStr
    currency: CurrencyCode


class VersionStamp(ResponseModel):
    """Champs ajoutés à chaque élément d'une liste paginée (``pagination.paginate``) et par D6."""

    version: int = Field(ge=1)
    etag: EtagStr
    updated_at: IsoDateTimeUtc


ItemT = TypeVar("ItemT", bound=ResponseModel)


class Page(ResponseModel, Generic[ItemT]):
    """Page de liste D3 : ``items`` + curseur opaque de la page suivante."""

    items: list[ItemT]
    next_cursor: str | None
    has_more: bool
