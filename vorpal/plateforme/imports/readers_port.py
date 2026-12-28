"""Port de lecture de l'existant (brique H3, ADR-052, H3-3).

Chaque module qui reçoit des imports expose ``module.import_reader``. La Plateforme ne connaît que cette forme et
des types simples (R1) : aucun objet du domaine ne la traverse.

``records()`` rend, pour CHAQUE enregistrement (supprimés compris, leur code reste réservé)::

    {"id": str, "deleted": bool, "active": bool, "version": int | None,
     "values": {clé de champ du modèle: str | None}, "contacts": [{"name", "email", "phone", "role"}]}
"""

from __future__ import annotations

from typing import Any, Protocol


class ImportReader(Protocol):
    def records(self) -> list[dict[str, Any]]: ...

    def defaults(self) -> dict[str, str]:
        """Valeurs que le service appliquera à la création quand la cellule est vide."""
        ...

    def limits(self) -> dict[str, int]:
        """Longueurs maximales par champ (lues sur les colonnes) et bornes numériques."""
        ...
