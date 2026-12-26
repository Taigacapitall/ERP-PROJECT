"""Correspondance entre les en-têtes d'un fichier et les champs d'un modèle (brique H2, ADR-045).

Calcul PUR et déterministe : normalisation (casse, accents, espaces, ponctuation) puis synonymes déclarés, sans
ressemblance approximative. Au moindre doute (deux colonnes pour un champ), rien n'est proposé. L'utilisateur peut
ensuite imposer ses choix ; une colonne ne sert jamais à deux champs. Les colonnes désignées par leur POSITION
(les en-têtes peuvent être vides ou en double) ; les colonnes non utilisées sont conservées et listées.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from vorpal.plateforme.imports.errors import ImportRefused
from vorpal.plateforme.imports.templates import Field, Template

Source = Literal["auto", "manual"]


def normalize(text: str) -> str:
    """Lettres et chiffres seuls, sans accents, en minuscules."""
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(c for c in decomposed if c.isalnum()).casefold()


def aliases(item: Field) -> frozenset[str]:
    """Écritures reconnues d'un champ (normalisées)."""
    return frozenset(normalize(t) for t in (item.key, item.fr, item.en, *item.synonyms)) - {""}


@dataclass(frozen=True)
class Proposal:
    columns: dict[str, tuple[int | None, Source | None]]  # champ -> (position, origine), dans l'ordre du modèle
    unmatched: tuple[int, ...]
    missing_required: tuple[str, ...]
    ambiguous: dict[str, tuple[int, ...]]  # champ -> colonnes candidates


def _invalid(detail: str) -> ImportRefused:
    return ImportRefused("invalid_mapping", detail)


def propose(template: Template, headers: Sequence[str], choices: Mapping[str, int | None] | None = None) -> Proposal:
    """``choices`` : champ -> position imposée, ou ``None`` pour ne rien associer à ce champ."""
    chosen = dict(choices or {})
    known = {item.key for item in template.fields}
    if set(chosen) - known:
        raise _invalid("La correspondance désigne un champ absent de ce modèle.")
    taken = [c for c in chosen.values() if c is not None]
    if any(not 0 <= c < len(headers) for c in taken):
        raise _invalid("La correspondance désigne une colonne absente du fichier.")
    if len(taken) != len(set(taken)):
        raise _invalid("Une même colonne ne peut pas servir à deux champs.")

    normalized = [normalize(h) for h in headers]
    candidates = {
        item.key: tuple(i for i, h in enumerate(normalized) if h in aliases(item)) for item in template.fields
    }
    columns: dict[str, tuple[int | None, Source | None]] = {}
    ambiguous: dict[str, tuple[int, ...]] = {}
    for item in template.fields:
        if item.key in chosen:
            column = chosen[item.key]
            columns[item.key] = (column, None if column is None else "manual")
            continue
        found = tuple(i for i in candidates[item.key] if i not in taken)
        if len(found) == 1:
            columns[item.key] = (found[0], "auto")
            continue
        columns[item.key] = (None, None)
        if found:
            ambiguous[item.key] = found
    used = {c for c, _ in columns.values() if c is not None}
    return Proposal(
        columns=columns,
        unmatched=tuple(i for i in range(len(headers)) if i not in used),
        missing_required=tuple(f.key for f in template.fields if f.required and columns[f.key][0] is None),
        ambiguous=ambiguous,
    )
