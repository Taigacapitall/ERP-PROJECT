"""Journaux JSON (G5) : une ligne par événement, sans donnée sensible.

Trois protections, toutes posées sur le HANDLER (un filtre de logger ne voit pas les sous-loggers) :
``RedactingFilter`` (B2) pour les secrets connus, un nettoyage de chaque message, et une trace
d'exception réduite au type et aux emplacements : le MESSAGE d'une exception n'est jamais écrit,
il peut contenir des données d'entreprise (paramètres SQL, valeurs saisies).
"""

from __future__ import annotations

import json
import logging
import os
import re
import sys
import traceback
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import IO

from vorpal.plateforme.api.context import request_id_var
from vorpal.plateforme.security.secrets import RedactingFilter, Secret

ACCESS_LOGGER = "vorpal.access"
MAX_MESSAGE = 2000
# Champs structurés acceptés via ``extra=`` : liste blanche, rien d'autre n'est recopié.
FIELDS = ("request_id", "method", "route", "status", "duration_ms", "entreprise_id", "utilisateur_id")

_HANDLER_MARK = "_vorpal_g5"
_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\[(SQL|parameters):.*", re.DOTALL), "[détail SQL retiré]"),
    (re.compile(r"(\w+://)[^/\s]*@"), r"\1***@"),
    (re.compile(r"(?i)\b(password|passwd|secret|token|api_key)=[^\s&,;]+"), r"\1=***"),
    (re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]+"), "Bearer ***"),
    (re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+"), "***"),
    (re.compile(r"\?[^\s\"']*=[^\s\"']*"), "?***"),
)
_SECRET_VARIABLES = (
    "VORPAL_MASTER_KEY",
    "VORPAL_MASTER_KEYS",
    "VORPAL_METRICS_TOKEN",
    "VORPAL_ALERT_WEBHOOK_URL",
    "VORPAL_ALERT_SMTP_PASSWORD",
    "VORPAL_CONTROL_DATABASE_URL",
    "VORPAL_ADMIN_DATABASE_URL",
)


def clean(message: str) -> str:
    for pattern, replacement in _PATTERNS:
        message = pattern.sub(replacement, message)
    return message[:MAX_MESSAGE]


class _SafeRedactingFilter(RedactingFilter):
    """Un message mal formé ne doit ni faire échouer l'appelant ni partir non masqué."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            return super().filter(record)
        except Exception:
            record.msg, record.args = "message de journal illisible", None
            return True


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, object] = {
            "time": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "message": clean(record.getMessage()),
        }
        request_id = request_id_var.get()
        if request_id:
            entry["request_id"] = request_id
        for name in FIELDS:
            value = record.__dict__.get(name)
            if value is not None:
                entry[name] = value
        if record.exc_info and record.exc_info[0] is not None:
            kind, _, trace = record.exc_info
            entry["exception"] = f"{kind.__module__}.{kind.__qualname__}"
            entry["stack"] = [
                f"{frame.filename}:{frame.lineno} {frame.name}"
                for frame in traceback.extract_tb(trace)[-30:]
            ]
        return json.dumps(entry, ensure_ascii=False, default=str)


def configure_logging(env: Mapping[str, str] | None = None, *, stream: IO[str] | None = None) -> None:
    """Pose le handler JSON sur le logger racine (idempotent ; les handlers tiers sont conservés)."""
    source = os.environ if env is None else env
    handler = logging.StreamHandler(stream or sys.stdout)
    handler.setFormatter(JsonFormatter())
    handler.addFilter(
        _SafeRedactingFilter([Secret(source[n]) for n in _SECRET_VARIABLES if source.get(n)])
    )
    setattr(handler, _HANDLER_MARK, True)
    root = logging.getLogger()
    for old in [h for h in root.handlers if getattr(h, _HANDLER_MARK, False)]:
        root.removeHandler(old)
    root.addHandler(handler)
    level = source.get("VORPAL_LOG_LEVEL", "INFO").strip().upper()
    root.setLevel(level if level in ("DEBUG", "INFO", "WARNING", "ERROR") else "INFO")
    logging.getLogger("alembic.runtime.migration").setLevel(logging.WARNING)  # bavard à chaque /readyz
    # Uvicorn : ses lignes d'accès contiennent l'URL complète, on les coupe ; ses erreurs passent en JSON.
    logging.getLogger("uvicorn.access").disabled = True
    for name in ("uvicorn", "uvicorn.error"):
        logger = logging.getLogger(name)
        logger.handlers.clear()
        logger.propagate = True
