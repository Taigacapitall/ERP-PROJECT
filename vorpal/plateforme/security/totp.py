"""Double authentification par application TOTP (brique B5, RFC 6238).

- TOTP : HMAC-SHA1, 6 chiffres, pas de 30 s, tolérance de ±1 pas (décalage d'horloge). Implémenté
  avec la bibliothèque standard (RFC 4226/6238, vecteurs de test officiels) : aucune dépendance.
- Anti-rejeu : l'étape du dernier code accepté est conservée ; un code d'une étape déjà utilisée
  (ou antérieure) est refusé. La mise à jour est un compare-and-swap : deux requêtes simultanées
  avec le même code ne passent jamais toutes les deux.
- Secret chiffré par enveloppe (B2, contexte ``totp:<utilisateur>``) ; jamais en clair en base.
- 10 codes de secours de 80 bits, à usage unique ; seule l'empreinte SHA-256 est stockée. Ils sont
  affichés une seule fois, à la confirmation de l'enrôlement (ou à leur régénération).
- ``requires_enrollment`` : le rôle de l'utilisateur dans l'entreprise exige la 2FA (colonne
  ``roles.exige_2fa``) et aucun facteur n'est actif.

Les fonctions de base de données font un ``flush`` et ne valident jamais la transaction.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import struct
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Any, cast
from urllib.parse import quote

from sqlalchemy import delete, func, select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.orm import Session

from vorpal.core.errors import ConflictError, VorpalError
from vorpal.plateforme.control.models import (
    Appartenance,
    CodeSecours,
    FacteurTotp,
    Role,
    Utilisateur,
)
from vorpal.plateforme.security.clock import Clock, utc_now

if TYPE_CHECKING:
    from vorpal.plateforme.security.secrets import SecretBox

ISSUER = "Vorpal"
DIGITS = 6
PERIOD = 30
WINDOW = 1
BACKUP_CODE_COUNT = 10
_BACKUP_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # sans 0, 1, I, O
_BACKUP_LENGTH = 16


class TotpError(VorpalError):
    """Erreur de double authentification."""


class TotpAlreadyEnrolledError(ConflictError):
    def __init__(self) -> None:
        super().__init__(
            "La double authentification est déjà activée.", code="totp_already_enrolled"
        )


class SecondFactorRequiredError(VorpalError):
    """Mot de passe correct, mais un code de double authentification est nécessaire."""

    def __init__(self) -> None:
        super().__init__("Un code de vérification est requis.", code="totp_required")


class InvalidSecondFactorError(VorpalError):
    """Code TOTP ou code de secours invalide, déjà utilisé ou non vérifiable."""

    def __init__(self) -> None:
        super().__init__("Code de vérification invalide.", code="totp_invalid")


# -- Fonctions pures (RFC 4226 / 6238) -------------------------------------------------------------
def generate_secret() -> str:
    """Secret de 160 bits en Base32 (sans remplissage), comme attendu des applications TOTP."""
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")


def _key(secret: str) -> bytes:
    padded = secret.strip().replace(" ", "").upper()
    padded += "=" * (-len(padded) % 8)
    return base64.b32decode(padded)


def hotp(key: bytes, counter: int, digits: int = DIGITS) -> str:
    mac = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = mac[-1] & 0x0F
    value = struct.unpack(">I", mac[offset : offset + 4])[0] & 0x7FFFFFFF
    return f"{value % 10**digits:0{digits}d}"


def step_of(at: datetime, period: int = PERIOD) -> int:
    return int(at.timestamp()) // period


def totp_code(secret: str, at: datetime, *, period: int = PERIOD, digits: int = DIGITS) -> str:
    return hotp(_key(secret), step_of(at, period), digits)


def match_step(
    secret: str,
    code: str,
    at: datetime,
    *,
    window: int = WINDOW,
    min_step: int | None = None,
    period: int = PERIOD,
    digits: int = DIGITS,
) -> int | None:
    """Étape correspondant au code (dans ±``window`` pas), ou ``None``.

    Une étape inférieure ou égale à ``min_step`` (dernière étape déjà acceptée) est refusée.
    """
    cleaned = code.replace(" ", "")
    if len(cleaned) != digits or not (cleaned.isascii() and cleaned.isdigit()):
        return None
    key = _key(secret)
    current = step_of(at, period)
    found: int | None = None
    for step in range(current - window, current + window + 1):
        if hmac.compare_digest(hotp(key, step, digits), cleaned):
            found = step
    if found is None or (min_step is not None and found <= min_step):
        return None
    return found


def provisioning_uri(secret: str, account: str, issuer: str = ISSUER) -> str:
    """URI ``otpauth://`` à présenter en code QR ou à saisir dans l'application."""
    label = f"{quote(issuer, safe='')}:{quote(account, safe='')}"
    return (
        f"otpauth://totp/{label}?secret={secret}&issuer={quote(issuer, safe='')}"
        f"&algorithm=SHA1&digits={DIGITS}&period={PERIOD}"
    )


# -- Codes de secours -------------------------------------------------------------------------------
def generate_backup_code() -> str:
    raw = "".join(secrets.choice(_BACKUP_ALPHABET) for _ in range(_BACKUP_LENGTH))
    return "-".join(raw[i : i + 4] for i in range(0, _BACKUP_LENGTH, 4))


def normalize_backup_code(raw: str) -> str:
    return raw.strip().upper().replace("-", "").replace(" ", "")


def looks_like_backup_code(normalized: str) -> bool:
    return len(normalized) == _BACKUP_LENGTH and all(c in _BACKUP_ALPHABET for c in normalized)


def hash_backup_code(user_id: str, normalized: str) -> str:
    return hashlib.sha256(f"vorpal-backup:{user_id}:{normalized}".encode()).hexdigest()


# -- Accès base -------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Enrollment:
    secret: str
    uri: str


def has_active_factor(db: Session, user_id: str) -> bool:
    factor = db.get(FacteurTotp, user_id, populate_existing=True)
    return factor is not None and factor.actif


def requires_enrollment(db: Session, user_id: str, entreprise_id: str) -> bool:
    """Le rôle exige la 2FA dans cette entreprise et l'utilisateur n'a pas de facteur actif."""
    exige = db.scalar(
        select(Role.exige_2fa)
        .join(Appartenance, Appartenance.role_id == Role.id)
        .where(
            Appartenance.utilisateur_id == user_id,
            Appartenance.entreprise_id == entreprise_id,
            Appartenance.actif.is_(True),
        )
    )
    return bool(exige) and not has_active_factor(db, user_id)


class TotpService:
    def __init__(
        self,
        box: SecretBox,
        clock: Clock = utc_now,
        issuer: str = ISSUER,
        window: int = WINDOW,
    ) -> None:
        self._box = box
        self.clock = clock
        self.issuer = issuer
        self.window = window

    @staticmethod
    def _context(user_id: str) -> str:
        return f"totp:{user_id}"

    def begin_enrollment(self, db: Session, user: Utilisateur) -> Enrollment:
        """Génère un secret (non actif tant qu'il n'est pas confirmé). Relancer le remplace."""
        factor = db.get(FacteurTotp, user.id, populate_existing=True)
        if factor is not None and factor.actif:
            raise TotpAlreadyEnrolledError
        secret = generate_secret()
        encrypted = self._box.encrypt(secret, self._context(user.id))
        if factor is None:
            db.add(
                FacteurTotp(
                    utilisateur_id=user.id, secret_chiffre=encrypted, actif=False, derniere_etape=0
                )
            )
        else:
            factor.secret_chiffre = encrypted
            factor.derniere_etape = 0
        db.flush()
        return Enrollment(secret=secret, uri=provisioning_uri(secret, user.email, self.issuer))

    def confirm_enrollment(self, db: Session, user_id: str, code: str) -> list[str]:
        """Active le facteur si le code est valide ; retourne les codes de secours (une fois)."""
        factor = db.get(FacteurTotp, user_id, populate_existing=True)
        if factor is None or factor.actif:
            raise TotpError("Aucun enrôlement en cours.", code="totp_no_enrollment")
        secret = self._box.decrypt_text(factor.secret_chiffre, self._context(user_id))
        step = match_step(secret, code, self.clock(), window=self.window)
        if step is None:
            raise InvalidSecondFactorError
        factor.actif = True
        factor.active_le = self.clock()
        factor.derniere_etape = step
        return self._replace_backup_codes(db, user_id)

    def verify(self, db: Session, user_id: str, code: str) -> bool:
        """Vérifie un code TOTP ou un code de secours ; chaque code ne sert qu'une fois."""
        factor = db.get(FacteurTotp, user_id, populate_existing=True)
        if factor is None or not factor.actif:
            return False
        normalized = normalize_backup_code(code)
        if looks_like_backup_code(normalized):
            return self._consume_backup_code(db, user_id, normalized)
        secret = self._box.decrypt_text(factor.secret_chiffre, self._context(user_id))
        step = match_step(
            secret, code, self.clock(), window=self.window, min_step=factor.derniere_etape
        )
        if step is None:
            return False
        result = cast(
            "CursorResult[Any]",
            db.execute(
                update(FacteurTotp)
                .where(FacteurTotp.utilisateur_id == user_id, FacteurTotp.derniere_etape < step)
                .values(derniere_etape=step)
            ),
        )
        return result.rowcount == 1

    def regenerate_backup_codes(self, db: Session, user_id: str) -> list[str]:
        """Remplace tous les codes de secours (les anciens cessent de fonctionner)."""
        if not has_active_factor(db, user_id):
            raise TotpError("La double authentification n'est pas activée.", code="totp_inactive")
        return self._replace_backup_codes(db, user_id)

    def remaining_backup_codes(self, db: Session, user_id: str) -> int:
        count = db.scalar(
            select(func.count())
            .select_from(CodeSecours)
            .where(CodeSecours.utilisateur_id == user_id, CodeSecours.utilise_le.is_(None))
        )
        return int(count or 0)

    def disable(self, db: Session, user_id: str) -> None:
        """Supprime le facteur et les codes de secours (l'appelant journalise et révoque)."""
        db.execute(delete(CodeSecours).where(CodeSecours.utilisateur_id == user_id))
        db.execute(delete(FacteurTotp).where(FacteurTotp.utilisateur_id == user_id))
        db.flush()

    def _replace_backup_codes(self, db: Session, user_id: str) -> list[str]:
        db.execute(delete(CodeSecours).where(CodeSecours.utilisateur_id == user_id))
        codes: list[str] = []
        while len(codes) < BACKUP_CODE_COUNT:
            candidate = generate_backup_code()
            if candidate not in codes:
                codes.append(candidate)
        for code in codes:
            digest = hash_backup_code(user_id, normalize_backup_code(code))
            db.add(CodeSecours(utilisateur_id=user_id, code_hash=digest))
        db.flush()
        return codes

    def _consume_backup_code(self, db: Session, user_id: str, normalized: str) -> bool:
        result = cast(
            "CursorResult[Any]",
            db.execute(
                update(CodeSecours)
                .where(
                    CodeSecours.utilisateur_id == user_id,
                    CodeSecours.code_hash == hash_backup_code(user_id, normalized),
                    CodeSecours.utilise_le.is_(None),
                )
                .values(utilise_le=self.clock())
            ),
        )
        return result.rowcount == 1
