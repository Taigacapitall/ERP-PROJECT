"""Réglages de l'API (brique D1), lus depuis l'environnement.

Comme ``RuntimeSettings`` (C3) : valeurs par défaut sûres, surcharge par variables d'environnement,
refus explicite d'une valeur invalide (jamais d'interprétation silencieuse).

- ``VORPAL_CORS_ORIGINS`` : origines autorisées, séparées par des virgules (liste blanche explicite,
  §5.2). Vide par défaut : aucune origine tierce. ``*`` et ``null`` sont refusés (les cookies de
  session exigent des origines nommées).
- ``VORPAL_HSTS_MAX_AGE`` : durée HSTS en secondes (0 désactive l'en-tête).
- ``VORPAL_READINESS_TIMEOUT`` : délai maximal d'une vérification de ``/readyz``, en secondes.
"""

from __future__ import annotations

import math
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass

from vorpal.core.errors import ValidationError

# schéma://hôte[:port], sans chemin, requête, identifiants ni caractère générique.
_ORIGIN = re.compile(r"^https?://[a-z0-9]([a-z0-9.-]*[a-z0-9])?(:[0-9]{1,5})?$")

DEFAULT_HSTS_MAX_AGE = 365 * 24 * 3600


def parse_origins(raw: str) -> tuple[str, ...]:
    """Origines CORS : minuscules, sans doublon, ordre conservé ; toute entrée invalide est refusée."""
    origins: list[str] = []
    for item in raw.split(","):
        origin = item.strip().lower()
        if not origin:
            continue
        if not _ORIGIN.fullmatch(origin):
            raise ValidationError(
                f"Origine CORS invalide : {item.strip()!r} (attendu : https://hote[:port]).",
                code="invalid_setting",
            )
        if origin not in origins:
            origins.append(origin)
    return tuple(origins)


@dataclass(frozen=True)
class ApiSettings:
    cors_origins: tuple[str, ...] = ()
    hsts_max_age: int = DEFAULT_HSTS_MAX_AGE
    readiness_timeout: float = 2.0

    def __post_init__(self) -> None:
        # Même validation qu'à la lecture de l'environnement : un ApiSettings(...) construit à la
        # main ne contourne pas la liste blanche.
        object.__setattr__(self, "cors_origins", parse_origins(",".join(self.cors_origins)))
        if self.hsts_max_age < 0:
            raise ValidationError("hsts_max_age ne peut pas être négatif.", code="invalid_setting")
        if not math.isfinite(self.readiness_timeout) or self.readiness_timeout <= 0:
            raise ValidationError(
                "readiness_timeout doit être un nombre positif.", code="invalid_setting"
            )

    @classmethod
    def from_environ(cls, env: Mapping[str, str] | None = None) -> ApiSettings:
        source = os.environ if env is None else env
        defaults = cls()

        def number(name: str, default: float, kind: type[int] | type[float]) -> float:
            raw = source.get(name)
            if raw is None or not raw.strip():
                return default
            try:
                return kind(raw.strip())
            except ValueError as exc:
                raise ValidationError(
                    f"{name} doit être un nombre.", code="invalid_setting"
                ) from exc

        return cls(
            cors_origins=parse_origins(source.get("VORPAL_CORS_ORIGINS", "")),
            hsts_max_age=int(number("VORPAL_HSTS_MAX_AGE", defaults.hsts_max_age, int)),
            readiness_timeout=float(
                number("VORPAL_READINESS_TIMEOUT", defaults.readiness_timeout, float)
            ),
        )


# -- D7 : flux de changements -------------------------------------------------------------------------
DEFAULT_TOMBSTONE_RETENTION_DAYS = 90
MAX_TOMBSTONE_RETENTION_DAYS = 3650


@dataclass(frozen=True)
class ChangesSettings:
    """Réglages du flux de changements (D7), lus depuis l'environnement.

    ``VORPAL_CHANGES_TOMBSTONE_DAYS`` : durée de conservation des marqueurs de suppression dans le
    journal (1 à 3650 jours, 90 par défaut, A_VALIDER). Un client qui se synchronise au moins une fois
    dans cette durée voit toutes les suppressions ; au-delà, son curseur est refusé (410
    ``cursor_expired``) et il repart de zéro. Unique source de la valeur : le compactage la reçoit d'ici.
    """

    tombstone_retention_days: int = DEFAULT_TOMBSTONE_RETENTION_DAYS

    def __post_init__(self) -> None:
        if not 1 <= self.tombstone_retention_days <= MAX_TOMBSTONE_RETENTION_DAYS:
            raise ValidationError(
                f"tombstone_retention_days doit être compris entre 1 et {MAX_TOMBSTONE_RETENTION_DAYS}.",
                code="invalid_setting",
            )

    @classmethod
    def from_environ(cls, env: Mapping[str, str] | None = None) -> ChangesSettings:
        source = os.environ if env is None else env
        raw = source.get("VORPAL_CHANGES_TOMBSTONE_DAYS")
        if raw is None or not raw.strip():
            return cls()
        try:
            days = int(raw.strip())
        except ValueError as exc:
            raise ValidationError(
                "VORPAL_CHANGES_TOMBSTONE_DAYS doit être un nombre entier.", code="invalid_setting"
            ) from exc
        return cls(tombstone_retention_days=days)
