"""Refus d'une ligne d'import (H4, ADR-053) : partagé par les writers des modules et la Plateforme (R1/R2).

Seuls un code stable traverse cette frontière : jamais un message métier, qui peut citer le fichier.
Une erreur d'infrastructure (base injoignable, bogue) n'est PAS un refus : elle remonte et le lot sera repris.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from decimal import Decimal
from typing import Any

from sqlalchemy.exc import DataError, IntegrityError

from vorpal.core.errors import (
    ComplianceError,
    ConflictError,
    NotFoundError,
    ValidationError,
)

_CODE_PARAMS = frozenset({"customer_id", "supplier_id", "code"})


class LineRejected(Exception):
    """Refus métier d'une ligne : ``code`` stable, jamais de donnée du fichier."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class LineConflict(LineRejected):
    """L'existant n'est plus celui de l'aperçu : rien n'est écrit, la ligne est « en conflit »."""


@contextmanager
def business_refusals() -> Iterator[None]:
    """Traduit les erreurs d'un service métier ; le reste (infrastructure) n'est pas intercepté."""
    try:
        yield
    except ConflictError as exc:
        stale = exc.code == "version_conflict"
        raise LineConflict("changed_since_preview" if stale else "already_exists") from None
    except NotFoundError:
        raise LineConflict("changed_since_preview") from None
    except ValidationError:
        raise LineRejected("invalid_value") from None
    except ComplianceError:
        raise LineRejected("refused_by_rule") from None
    except (IntegrityError, DataError):
        raise LineRejected("rejected_by_database") from None


def record_matches(record: Mapping[str, Any], data: Mapping[str, Any]) -> bool:
    """L'enregistrement porte-t-il déjà ce que la ligne voulait écrire ? (reprise après arrêt)."""
    values: Mapping[str, str | None] = record["values"]
    for key, wanted in data.items():
        if key in _CODE_PARAMS:
            continue
        if key == "contacts":
            def shape(items: Any) -> list[tuple[str, ...]]:
                return [tuple(c.get(p) or "" for p in ("name", "email", "phone", "role")) for c in items]

            if shape(record.get("contacts", [])) != shape(wanted):
                return False
            continue
        found = values.get(key)
        if key == "reorder_threshold":
            if found is None or Decimal(found) != Decimal(str(wanted)):
                return False
        elif str(found or "") != str(wanted):
            return False
    return True
