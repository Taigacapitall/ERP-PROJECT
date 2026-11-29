"""Mots de passe (brique B3, cahier v1.1 §5.2 et §8.1).

Argon2id (réglage initial 19 Mio, 2 passes, parallélisme 1 : à ajuster sur le VPS réel, d'où
``Argon2Params``), 8 caractères minimum, 128 maximum (contre le déni de service), normalisation
NFKC, pas de règles de composition, collage autorisé, liste de mots courants refusés (comparaison
insensible à la casse), indicateur de force, mot de passe temporaire de réinitialisation.

Aucun mot de passe n'est journalisé, ni placé dans un ``repr`` ou un message d'exception.
"""

from __future__ import annotations

import math
import secrets
import time
import unicodedata
from dataclasses import dataclass
from functools import cache
from importlib import resources

from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError

from vorpal.core.errors import ValidationError, VorpalError

TEMPORARY_LENGTH = 8
# 32 symboles sans caractères ambigus (0/O, 1/I/l) : 32**8 ≈ 1,1e12 combinaisons.
_TEMPORARY_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


@dataclass(frozen=True)
class Argon2Params:
    """Paramètres Argon2id (réglage initial du cahier v1.1, à ajuster sur le VPS)."""

    memory_kib: int = 19456
    time_cost: int = 2
    parallelism: int = 1


@dataclass(frozen=True)
class PasswordPolicy:
    min_length: int = 8
    max_length: int = 128


@dataclass(frozen=True)
class HashTiming:
    samples: int
    mean_s: float
    p95_s: float


class PasswordPolicyError(ValidationError):
    """Mot de passe refusé par la politique (le message ne contient jamais le mot de passe)."""


class AuthenticationError(VorpalError):
    """Échec de connexion : message unique, identique pour tous les motifs d'échec."""

    def __init__(self) -> None:
        super().__init__("Identifiant ou mot de passe incorrect.", code="invalid_credentials")


@cache
def common_passwords() -> frozenset[str]:
    """Mots de passe courants (minuscules), chargés une fois depuis le fichier du paquet."""
    text = (
        resources.files("vorpal.plateforme.data")
        .joinpath("common_passwords.txt")
        .read_text(encoding="utf-8")
    )
    return frozenset(line.strip().casefold() for line in text.splitlines() if line.strip())


def normalize_password(password: str) -> str:
    return unicodedata.normalize("NFKC", password)


class PasswordService:
    """Hachage, vérification et politique des mots de passe."""

    def __init__(
        self, params: Argon2Params | None = None, policy: PasswordPolicy | None = None
    ) -> None:
        self.params = params or Argon2Params()
        self.policy = policy or PasswordPolicy()
        self._ph = PasswordHasher(
            time_cost=self.params.time_cost,
            memory_cost=self.params.memory_kib,
            parallelism=self.params.parallelism,
            type=Type.ID,
        )
        # Faux hash (mot de passe aléatoire jeté) pour le temps constant des comptes inconnus.
        self._dummy = self.hash_unchecked(secrets.token_urlsafe(16))

    def __repr__(self) -> str:
        return f"PasswordService(params={self.params!r}, policy={self.policy!r})"

    # -- politique --------------------------------------------------------------------------
    def validate(self, password: str, *, email: str | None = None) -> str:
        """Retourne le mot de passe normalisé ou lève ``PasswordPolicyError``."""
        value = normalize_password(password)
        if len(value) < self.policy.min_length:
            raise PasswordPolicyError(
                f"Le mot de passe doit contenir au moins {self.policy.min_length} caractères.",
                code="password_too_short",
            )
        if len(value) > self.policy.max_length:
            raise PasswordPolicyError(
                f"Le mot de passe ne doit pas dépasser {self.policy.max_length} caractères.",
                code="password_too_long",
            )
        folded = value.casefold()
        if not folded.strip():
            raise PasswordPolicyError("Le mot de passe est vide.", code="password_blank")
        if folded in common_passwords():
            raise PasswordPolicyError(
                "Ce mot de passe est trop courant : choisissez-en un autre.",
                code="password_common",
            )
        if email is not None and folded == normalize_password(email).casefold():
            raise PasswordPolicyError(
                "Le mot de passe ne doit pas être identique à l'adresse e-mail.",
                code="password_equals_email",
            )
        return value

    def strength(self, password: str) -> int:
        """Indicateur de force simple de 0 (refusé par la politique) à 4."""
        try:
            value = self.validate(password)
        except PasswordPolicyError:
            return 0
        classes = sum(
            (
                any(c.islower() for c in value),
                any(c.isupper() for c in value),
                any(c.isdigit() for c in value),
                any(not c.isalnum() for c in value),
            )
        )
        score = 1 + (len(value) >= 12) + (len(value) >= 16) + (classes >= 3)
        return min(score, 4)

    def generate_temporary(self) -> str:
        """Mot de passe temporaire aléatoire (``secrets``), conforme à la politique."""
        length = max(TEMPORARY_LENGTH, self.policy.min_length)
        while True:
            candidate = "".join(secrets.choice(_TEMPORARY_ALPHABET) for _ in range(length))
            try:
                self.validate(candidate)
            except PasswordPolicyError:
                continue
            return candidate

    # -- hachage ----------------------------------------------------------------------------
    def hash(self, password: str, *, email: str | None = None) -> str:
        return self._ph.hash(self.validate(password, email=email))

    def hash_unchecked(self, password: str) -> str:
        """Hache sans appliquer la politique (re-hachage d'un mot de passe déjà accepté)."""
        return self._ph.hash(normalize_password(password))

    def needs_rehash(self, hashed: str) -> bool:
        return self._ph.check_needs_rehash(hashed)

    def _argon_verify(self, hashed: str, candidate: str) -> bool:
        try:
            return self._ph.verify(hashed, candidate)
        except (VerificationError, InvalidHashError):
            return False

    def _prepare(self, password: str) -> str:
        # Borne le coût avant toute normalisation ; un candidat trop long ne peut pas correspondre.
        if len(password) > self.policy.max_length * 4:
            return ""
        value = normalize_password(password)
        return value if len(value) <= self.policy.max_length else ""

    def verify(self, hashed: str, password: str) -> bool:
        candidate = self._prepare(password)
        return bool(candidate) and self._argon_verify(hashed, candidate)

    def dummy_verify(self, password: str) -> None:
        """Calcul Argon2id sur un faux hash : même coût qu'une vraie vérification."""
        self._argon_verify(self._dummy, self._prepare(password))

    # -- mesure -----------------------------------------------------------------------------
    def measure(self, samples: int = 20) -> HashTiming:
        """Temps d'une vérification Argon2id (cible < 800 ms au 95e centile, à mesurer sur le VPS)."""
        times: list[float] = []
        for _ in range(samples):
            start = time.perf_counter()
            self._argon_verify(self._dummy, "mesure-du-temps-de-verification")
            times.append(time.perf_counter() - start)
        times.sort()
        p95 = times[max(0, math.ceil(0.95 * len(times)) - 1)]
        return HashTiming(samples=samples, mean_s=sum(times) / len(times), p95_s=p95)
