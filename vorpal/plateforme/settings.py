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
from dataclasses import dataclass, field
from datetime import time, timedelta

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
    # G5 : vide = /metrics désactivé (404) ; chemin dont l'espace libre est mesuré.
    metrics_token: str = field(default="", repr=False)
    disk_path: str = "."

    def __post_init__(self) -> None:
        # Même validation qu'à la lecture de l'environnement : un ApiSettings(...) construit à la
        # main ne contourne pas la liste blanche.
        object.__setattr__(self, "cors_origins", parse_origins(",".join(self.cors_origins)))
        if self.metrics_token and len(self.metrics_token) < 16:
            raise ValidationError(
                "VORPAL_METRICS_TOKEN doit compter au moins 16 caractères.", code="invalid_setting"
            )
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
            metrics_token=source.get("VORPAL_METRICS_TOKEN", "").strip(),
            disk_path=source.get("VORPAL_DISK_PATH", "").strip() or defaults.disk_path,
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


_HHMM = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


def _jobs_int(source: Mapping[str, str], name: str, default: int) -> int:
    raw = source.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        return int(raw.strip())
    except ValueError as exc:
        raise ValidationError(f"{name} doit être un nombre entier.", code="invalid_setting") from exc


def _jobs_time(source: Mapping[str, str], name: str, default: time) -> time:
    raw = source.get(name)
    if raw is None or not raw.strip():
        return default
    found = _HHMM.fullmatch(raw.strip())
    if found is None:
        raise ValidationError(f"{name} doit être une heure UTC « HH:MM ».", code="invalid_setting")
    return time(int(found.group(1)), int(found.group(2)))


@dataclass(frozen=True)
class JobsSettings:
    """Réglages de la file de tâches (G2), lus depuis l'environnement (``VORPAL_JOBS_*``).

    Bail : un worker réserve une tâche ``lease`` secondes et le renouvelle toutes les ``heartbeat``
    secondes ; un worker tué est donc remplacé au plus ``lease`` secondes après sa dernière
    pulsation. Le bail doit couvrir au moins trois pulsations (une pulsation manquée ne coûte pas la
    tâche). Relance : délai doublé à chaque échec, de ``retry_base`` à ``retry_cap``. Récurrences : la
    purge d'idempotence est périodique, le compactage D7 et la purge des tâches sont quotidiens (UTC).
    Valeurs par défaut A_VALIDER (VPS modeste : un worker, une tâche à la fois).
    """

    lease: timedelta = timedelta(seconds=60)
    heartbeat: timedelta = timedelta(seconds=20)
    poll: timedelta = timedelta(seconds=5)
    max_attempts: int = 5
    retry_base: timedelta = timedelta(seconds=30)
    retry_cap: timedelta = timedelta(hours=1)
    done_retention: timedelta = timedelta(days=7)
    failed_retention: timedelta = timedelta(days=30)
    idempotency_purge_every: timedelta = timedelta(hours=1)
    compact_at: time = time(2, 0)
    task_purge_at: time = time(3, 30)
    batch_size: int = 500

    def __post_init__(self) -> None:
        durations = (
            self.lease, self.heartbeat, self.poll, self.retry_base, self.retry_cap,
            self.done_retention, self.failed_retention, self.idempotency_purge_every,
        )  # fmt: skip
        if any(d <= timedelta(0) for d in durations):
            raise ValidationError("Les durées de la file de tâches doivent être positives.", code="invalid_setting")
        if self.heartbeat * 3 > self.lease:
            raise ValidationError(
                "Le bail doit couvrir au moins trois pulsations (VORPAL_JOBS_LEASE_SECONDS).", code="invalid_setting"
            )
        if self.retry_base > self.retry_cap:
            raise ValidationError(
                "VORPAL_JOBS_RETRY_BASE_SECONDS dépasse VORPAL_JOBS_RETRY_CAP_SECONDS.", code="invalid_setting"
            )
        if not 1 <= self.max_attempts <= 100:
            raise ValidationError("VORPAL_JOBS_MAX_ATTEMPTS doit être compris entre 1 et 100.", code="invalid_setting")
        if not 1 <= self.batch_size <= 10_000:
            raise ValidationError("VORPAL_JOBS_BATCH_SIZE doit être compris entre 1 et 10000.", code="invalid_setting")

    @classmethod
    def from_environ(cls, env: Mapping[str, str] | None = None) -> JobsSettings:
        source = os.environ if env is None else env
        defaults = cls()

        def seconds(name: str, default: timedelta) -> timedelta:
            return timedelta(seconds=_jobs_int(source, name, int(default.total_seconds())))

        def days(name: str, default: timedelta) -> timedelta:
            return timedelta(days=_jobs_int(source, name, default.days))

        return cls(
            lease=seconds("VORPAL_JOBS_LEASE_SECONDS", defaults.lease),
            heartbeat=seconds("VORPAL_JOBS_HEARTBEAT_SECONDS", defaults.heartbeat),
            poll=seconds("VORPAL_JOBS_POLL_SECONDS", defaults.poll),
            max_attempts=_jobs_int(source, "VORPAL_JOBS_MAX_ATTEMPTS", defaults.max_attempts),
            retry_base=seconds("VORPAL_JOBS_RETRY_BASE_SECONDS", defaults.retry_base),
            retry_cap=seconds("VORPAL_JOBS_RETRY_CAP_SECONDS", defaults.retry_cap),
            done_retention=days("VORPAL_JOBS_DONE_RETENTION_DAYS", defaults.done_retention),
            failed_retention=days("VORPAL_JOBS_FAILED_RETENTION_DAYS", defaults.failed_retention),
            idempotency_purge_every=seconds(
                "VORPAL_JOBS_IDEMPOTENCY_PURGE_SECONDS", defaults.idempotency_purge_every
            ),
            compact_at=_jobs_time(source, "VORPAL_JOBS_COMPACT_AT", defaults.compact_at),
            task_purge_at=_jobs_time(source, "VORPAL_JOBS_TASK_PURGE_AT", defaults.task_purge_at),
            batch_size=_jobs_int(source, "VORPAL_JOBS_BATCH_SIZE", defaults.batch_size),
        )
