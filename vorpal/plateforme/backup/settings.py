"""Réglages des sauvegardes (``VORPAL_BACKUP_*``)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from vorpal.core.errors import ValidationError


@dataclass(frozen=True)
class BackupSettings:
    directory: Path
    offsite: Path | None
    pg_dump: str = "pg_dump"
    timeout: float = 3600.0

    def __post_init__(self) -> None:
        if self.timeout <= 0:
            raise ValidationError("VORPAL_BACKUP_TIMEOUT_SECONDS doit être positif.", code="invalid_setting")
        if self.offsite is not None:
            a, b = self.directory.resolve(), self.offsite.resolve()
            if a.is_relative_to(b) or b.is_relative_to(a):
                raise ValidationError(
                    "La copie hors serveur doit être dans un dossier distinct.", code="invalid_setting"
                )

    @classmethod
    def from_environ(cls, env: Mapping[str, str]) -> BackupSettings:
        directory = env.get("VORPAL_BACKUP_DIR", "").strip()
        if not directory:
            raise ValidationError("VORPAL_BACKUP_DIR est absente.", code="missing_setting")
        offsite = env.get("VORPAL_BACKUP_OFFSITE_DIR", "").strip()
        if not offsite and env.get("VORPAL_BACKUP_ALLOW_NO_OFFSITE", "").strip() != "1":
            raise ValidationError(
                "VORPAL_BACKUP_OFFSITE_DIR est absente (copie hors serveur obligatoire). "
                "En développement seulement : VORPAL_BACKUP_ALLOW_NO_OFFSITE=1.",
                code="missing_setting",
            )
        raw = env.get("VORPAL_BACKUP_TIMEOUT_SECONDS", "").strip()
        try:
            timeout = float(raw) if raw else 3600.0
        except ValueError:
            raise ValidationError(
                "VORPAL_BACKUP_TIMEOUT_SECONDS doit être un nombre.", code="invalid_setting"
            ) from None
        return cls(
            Path(directory),
            Path(offsite) if offsite else None,
            env.get("VORPAL_PG_DUMP", "").strip() or "pg_dump",
            timeout,
        )
