"""Analyse stricte des parametres de liste (D3) : `limit`, `cursor`, `sort`, `filter[champ][operateur]`.

Aucune valeur du client n'est jamais interpretee comme du SQL : les champs et operateurs doivent figurer
dans la description fournie par le module (liste blanche), les valeurs sont converties en types Python
(dates, booleens, enumerations) puis passees en parametres lies par le module. Les messages d'erreur
n'echo jamais la valeur recue.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping

from vorpal.plateforme.api.errors import ApiError
from vorpal.plateforme.api.pagination import (
    DEFAULT_PAGE_SIZE,
    KIND_BOOL,
    KIND_DATE,
    KIND_DATETIME,
    KIND_ENUM,
    KIND_ID,
    KIND_STRING,
    FieldLike,
    FilterValue,
    ListQuery,
    Scalar,
    parse_date,
    parse_datetime,
)
from vorpal.plateforme.api.pagination import MAX_PAGE_SIZE as MAX_LIMIT

MAX_SORT_TERMS = 3
MAX_FILTERS = 10
MAX_IN_VALUES = 50
MAX_PARAM_LENGTH = 500
_FILTER_KEY = re.compile(r"^filter\[([a-z_]{1,40})\](?:\[([a-z]{1,12})\])?$")
_LIMIT = re.compile(r"^[0-9]{1,4}$")
_SORT_TERM = re.compile(r"^-?[a-z_]{1,40}$")
_RESERVED = {"limit", "cursor", "sort"}


def _bad(code: str, message: str) -> ApiError:
    return ApiError(422, code, message)


def _try_scalar(info: FieldLike, raw: str) -> Scalar | None:
    """Valeur typee, ou `None` si `raw` ne convient pas au type du champ."""
    kind = info.kind
    if kind in (KIND_ID, KIND_STRING):
        return raw if 0 < len(raw) <= 200 else None
    if kind == KIND_ENUM:
        return raw if raw in info.choices else None
    if kind == KIND_BOOL:
        return {"true": True, "false": False}.get(raw)
    try:
        if kind == KIND_DATE:
            return parse_date(raw)
        if kind == KIND_DATETIME:
            return parse_datetime(raw)
    except ValueError:
        return None
    return None


def _scalar(info: FieldLike, raw: str) -> Scalar:
    value = _try_scalar(info, raw)
    if value is None:
        raise _bad("invalid_filter", f"Valeur invalide pour le filtre '{info.name}'.")
    return value


def parse_list_query(
    params: Iterable[tuple[str, str]],
    fields: Mapping[str, FieldLike],
    *,
    default_limit: int = DEFAULT_PAGE_SIZE,
) -> ListQuery:
    """Valide les parametres de requete d'une liste. Tout parametre inconnu est refuse."""
    limit = default_limit
    cursor: str | None = None
    sort: tuple[tuple[str, bool], ...] = ()
    seen_limit = seen_cursor = seen_sort = False
    filters: list[tuple[str, str, FilterValue]] = []
    seen_filters: set[tuple[str, str]] = set()
    for name, raw in params:
        if len(raw) > MAX_PARAM_LENGTH:
            raise _bad("invalid_query", "Parametre trop long.")
        if name == "limit":
            if seen_limit or not _LIMIT.fullmatch(raw) or not 1 <= int(raw) <= MAX_LIMIT:
                raise _bad("invalid_limit", f"limit doit etre un entier entre 1 et {MAX_LIMIT}.")
            limit, seen_limit = int(raw), True
        elif name == "cursor":
            if seen_cursor or not raw:
                raise _bad("invalid_cursor", "Curseur invalide.")
            cursor, seen_cursor = raw, True
        elif name == "sort":
            if seen_sort:
                raise _bad("invalid_sort", "Le parametre sort ne peut etre fourni qu'une fois.")
            sort, seen_sort = _parse_sort(raw, fields), True
        else:
            match = _FILTER_KEY.fullmatch(name)
            if match is None or name in _RESERVED:
                raise _bad("invalid_query", "Parametre de requete inconnu.")
            field_name, op = match.group(1), match.group(2) or "eq"
            info = fields.get(field_name)
            if info is None or op not in info.ops:
                raise _bad("invalid_filter", "Filtre non autorise (champ ou operateur).")
            if (field_name, op) in seen_filters or len(filters) >= MAX_FILTERS:
                raise _bad("invalid_filter", "Filtre repete ou trop de filtres.")
            seen_filters.add((field_name, op))
            if op == "in":
                parts = raw.split(",")
                if not 0 < len(parts) <= MAX_IN_VALUES:
                    raise _bad("invalid_filter", f"Filtre 'in' invalide sur '{field_name}'.")
                values = tuple(str(_scalar(info, part)) for part in parts)
                filters.append((field_name, op, values))
            else:
                filters.append((field_name, op, _scalar(info, raw)))
    return ListQuery(limit=limit, cursor=cursor, sort=sort, filters=tuple(filters))


def _parse_sort(raw: str, fields: Mapping[str, FieldLike]) -> tuple[tuple[str, bool], ...]:
    terms: list[tuple[str, bool]] = []
    for part in raw.split(","):
        if not _SORT_TERM.fullmatch(part):
            raise _bad("invalid_sort", "Tri invalide.")
        descending = part.startswith("-")
        name = part.lstrip("-")
        info = fields.get(name)
        if info is None or not info.sortable or any(name == t[0] for t in terms):
            raise _bad("invalid_sort", "Tri non autorise sur ce champ.")
        terms.append((name, descending))
    if len(terms) > MAX_SORT_TERMS:
        raise _bad("invalid_sort", "Trop de criteres de tri.")
    return tuple(terms)
