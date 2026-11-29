"""CSRF à double soumission liée à la session (B4).

Le jeton est dérivé du secret de session par HMAC-SHA256 : il est lié à cette session (une
rotation en produit un nouveau), ne se stocke pas et ne peut pas être forgé sans l'identifiant de
session. Le client le reçoit à la connexion et le renvoie dans l'en-tête ``X-CSRF-Token``.
"""

from __future__ import annotations

import hashlib
import hmac

CSRF_HEADER = "X-CSRF-Token"
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


def csrf_token_for(session_token: str) -> str:
    return hmac.new(session_token.encode(), b"vorpal-csrf-v1", hashlib.sha256).hexdigest()


def requires_csrf(method: str) -> bool:
    return method.upper() not in SAFE_METHODS


def verify_csrf(session_token: str | None, submitted: str | None) -> bool:
    """Jeton absent, vide ou faux : refusé. Comparaison à temps constant."""
    if not session_token or not submitted:
        return False
    expected = csrf_token_for(session_token).encode()
    return hmac.compare_digest(expected, submitted.encode())
