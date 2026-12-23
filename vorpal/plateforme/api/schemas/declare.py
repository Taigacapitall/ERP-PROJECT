"""Déclaration documentaire des réponses d'une route (D8) : un seul endroit pour la forme de ``responses=``.

Les routes de la Plateforme rendent leur propre ``Response`` (``JSONResponse``, ``Response``) ; FastAPI ne
sait pas quel JSON elles produisent. ``contract`` fabrique l'entrée ``responses=`` qui le dit, SANS rien
changer à ce que la route renvoie (décision D8-2 : ``responses=`` documentaire, jamais ``response_model``,
qui validerait et filtrerait les réponses existantes). La conformité au JSON réel est prouvée par
``tests/plateforme/test_d8_response_contracts.py``.

Les erreurs communes (401, 403, 404, 422, 429, 500, 503) sont déjà posées sur chaque routeur par
``create_app`` ; ``errors=`` n'ajoute que les codes PROPRES à l'opération (voir les constantes ci-dessous).

Pour déclarer une nouvelle réponse typée : écrire le modèle dans le module de sa famille (``schemas/``),
puis sur le décorateur de la route : ``responses=contract(MonModele, errors=CONFLICT)``. Si la route
renvoie un ``dict`` annoté (``-> dict[str, Any]``), ajouter aussi ``response_model=None`` : sinon FastAPI
fusionne le modèle avec ``object`` générique dans l'OpenAPI.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from pydantic import BaseModel

from vorpal.plateforme.api.errors import Problem

#: Curseur ou paramètre de liste invalide (``invalid_cursor``).
LISTING: tuple[int, ...] = (400,)
#: En-tête ``If-Match`` ou ``Idempotency-Key`` invalide, ou ``If-Match`` refusé (``if_match_unsupported``).
HEADERS: tuple[int, ...] = (400,)
#: Écriture qui peut se heurter à l'état courant : règle métier, ``duplicate_id``, ``idempotency_in_progress``.
CONFLICT: tuple[int, ...] = (400, 409)
#: ``If-Match`` OBLIGATOIRE : absent (428) ou périmé (412, l'en-tête ETag donne la version courante).
IF_MATCH_REQUIRED: tuple[int, ...] = (400, 412, 428)
#: ``If-Match`` FACULTATIF : seul le 412 est possible.
IF_MATCH_OPTIONAL: tuple[int, ...] = (400, 412)

_DESCRIPTIONS: dict[int, str] = {
    400: "Requête mal formée : curseur ou en-tête (If-Match, Idempotency-Key) invalide.",
    408: "Envoi du fichier trop lent.",
    409: "Conflit avec l'état de la ressource (règle métier, identifiant déjà utilisé, clé d'idempotence en cours).",
    410: "Curseur expiré : repartir d'une synchronisation complète.",
    413: "Fichier trop volumineux (10 Mo au plus).",
    415: "Type de fichier refusé.",
    412: "Version périmée (l'en-tête ETag de la réponse donne la version courante).",
    428: "En-tête If-Match obligatoire.",
}

_ETAG = {
    "description": "Version de la ressource, à renvoyer dans If-Match pour la modifier.",
    "schema": {"type": "string"},
}
_LOCATION = {"description": "Adresse de la ressource créée.", "schema": {"type": "string"}}
_DISPOSITION = {"description": "attachment; filename=\"...\" (nom assaini).", "schema": {"type": "string"}}

Responses = dict[int | str, dict[str, Any]]


def problems(statuses: Iterable[int]) -> Responses:
    """Entrées ``responses=`` des erreurs propres à une opération (corps ``Problem``)."""
    return {
        status: {"model": Problem, "description": _DESCRIPTIONS[status]} for status in sorted(set(statuses))
    }


def contract(
    model: type[BaseModel] | None,
    *,
    status: int = 200,
    etag: bool = False,
    location: bool = False,
    errors: Iterable[int] = (),
) -> Responses:
    """Réponse de succès typée (``model``) plus les erreurs propres à la route.

    ``status`` doit être celui du décorateur (``status_code=``) ; ``etag`` et ``location`` documentent les
    en-têtes que la route pose déjà. ``model=None`` : réponse sans corps (204).
    """
    success: dict[str, Any] = {}
    if model is not None:
        success["model"] = model
    headers: dict[str, Any] = {}
    if etag:
        headers["ETag"] = _ETAG
    if location:
        headers["Location"] = _LOCATION
    if headers:
        success["headers"] = headers
    result: Responses = {status: success} if success else {}
    result.update(problems(errors))
    return result


def file_contract(media_type: str, *, description: str, errors: Iterable[int] = ()) -> Responses:
    """Réponse binaire ou texte téléchargeable (PDF, CSV, XLSX) : hors schéma JSON, type de contenu déclaré.

    À employer avec ``response_class=Response`` sur le décorateur, pour que l'OpenAPI ne laisse pas le
    corps JSON générique par défaut.
    """
    result: Responses = {
        200: {
            "description": description,
            "content": {media_type: {"schema": {"type": "string", "format": "binary"}}},
            "headers": {"Content-Disposition": _DISPOSITION},
        }
    }
    result.update(problems(errors))
    return result
