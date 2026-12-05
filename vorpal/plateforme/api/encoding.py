"""Encodage des echanges JSON (D3) : montants en chaines decimales, dates ISO 8601 UTC, UUID clients stricts."""

from __future__ import annotations

import dataclasses
import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from enum import Enum
from typing import Any

from vorpal.plateforme.api.errors import ApiError

_NIL = uuid.UUID(int=0)
_MAX = uuid.UUID(int=(1 << 128) - 1)


def decimal_str(value: Decimal) -> str:
    """Montant en chaine decimale (jamais de nombre JSON, jamais d'exposant)."""
    return format(value, "f")


def iso_utc(value: datetime) -> str:
    """Date-heure ISO 8601 en UTC (suffixe Z) ; une date-heure naive est refusee (ambigue)."""
    if value.tzinfo is None:
        raise ValueError("Date-heure sans fuseau : conversion UTC impossible.")
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def parse_client_uuid(raw: object, *, field_name: str = "id") -> str:
    """Valide un UUID fourni par le client : forme canonique minuscule, ni nul ni maximal.

    La forme canonique est exigee pour qu'un meme identifiant n'ait qu'une seule ecriture (sinon
    `ABC...` et `abc...` seraient deux cles distinctes en base).
    """
    if isinstance(raw, str) and len(raw) == 36:
        try:
            parsed = uuid.UUID(raw)
        except ValueError:
            parsed = None
        if parsed is not None and str(parsed) == raw and parsed not in (_NIL, _MAX):
            return raw
    raise ApiError(422, "invalid_uuid", f"Le champ '{field_name}' doit etre un UUID canonique en minuscules.")


def jsonable(value: Any) -> Any:
    """Convertit recursivement une entite en structure JSON (Decimal -> chaine, dates -> ISO, enums -> valeur)."""
    if value is None or isinstance(value, bool | int | str):
        return value
    if isinstance(value, Decimal):
        return decimal_str(value)
    if isinstance(value, datetime):
        return iso_utc(value)
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Enum):
        return jsonable(value.value)
    if isinstance(value, dict):
        return {str(k): jsonable(v) for k, v in value.items()}
    if isinstance(value, list | tuple | set | frozenset):
        return [jsonable(v) for v in value]
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {f.name: jsonable(getattr(value, f.name)) for f in dataclasses.fields(value)}
    if hasattr(value, "amount") and hasattr(value, "currency"):  # Money du Core
        return {"amount": jsonable(value.amount), "currency": jsonable(value.currency)}
    raise TypeError(f"Type non serialisable en JSON : {type(value).__name__}.")
