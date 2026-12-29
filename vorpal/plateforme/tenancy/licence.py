"""Jeton de licence du bureau (brique J6, ADR-059) : signature Ed25519, règles pures.

Format : ``base64url(JSON).base64url(signature)``, la signature portant sur la première partie telle
qu'elle est transmise. La clé PRIVÉE ne vit que sur le serveur ; l'application n'a que la clé publique.
"""

from __future__ import annotations

import base64
import json
from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import Literal

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

KEY_FILE_ENV = "VORPAL_LICENCE_PRIVATE_KEY_FILE"
DAYS_ENV = "VORPAL_LICENCE_JOURS_HORS_LIGNE"
DEFAULT_OFFLINE_DAYS = 7
MAX_OFFLINE_DAYS = 31

LicenceStatus = Literal["ok", "lecture_seule", "revoque"]


def offline_days(environ: Mapping[str, str]) -> int:
    """Durée de validité hors ligne, de 1 à 31 jours ; valeur illisible : 7."""
    try:
        days = int(environ.get(DAYS_ENV, ""))
    except ValueError:
        return DEFAULT_OFFLINE_DAYS
    return min(max(days, 1), MAX_OFFLINE_DAYS)


def load_private_key(environ: Mapping[str, str]) -> Ed25519PrivateKey | None:
    """``None`` si non configurée ou illisible : la route répond 503, sans rien signer."""
    path = environ.get(KEY_FILE_ENV)
    if not path:
        return None
    try:
        key = serialization.load_pem_private_key(Path(path).read_bytes(), password=None)
    except (OSError, ValueError, TypeError):
        return None
    return key if isinstance(key, Ed25519PrivateKey) else None


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def expiry(issued: datetime, days: int, due: date | None) -> datetime:
    """Fin de validité : durée hors ligne, sans jamais dépasser la fin du jour d'échéance (UTC)."""
    limit = issued + timedelta(days=days)
    if due is None:
        return limit
    return min(limit, datetime.combine(due + timedelta(days=1), time.min, tzinfo=UTC))


def sign_token(
    key: Ed25519PrivateKey,
    *,
    company_id: str,
    device_id: str,
    issued: datetime,
    expires: datetime,
    status: LicenceStatus,
    modules: Sequence[str],
) -> str:
    claims = {
        "v": 1,
        "ent": company_id,
        "dev": device_id,
        "iat": int(issued.timestamp()),
        "exp": int(expires.timestamp()),
        "statut": status,
        "modules": sorted(modules),
    }
    body = _b64(json.dumps(claims, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    return f"{body}.{_b64(key.sign(body.encode('ascii')))}"
