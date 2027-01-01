"""Connexion (B4) : limitation de débit, verrouillage, authentification, session, historique.

Indépendant de tout framework web. ``login`` valide (``commit``) lui-même, y compris avant de lever
une erreur : l'échec enregistré et le seau consommé ne doivent pas être perdus par un ``rollback``
de l'appelant. Erreurs : ``AuthenticationError`` (identique pour compte inconnu, désactivé ou mauvais
mot de passe) et ``TooManyAttemptsError`` (appliquée à tout identifiant, existant ou non).
Si ``must_change_password`` est vrai, l'appelant (D2) ne doit autoriser que le changement de mot de passe.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy.orm import Session

from vorpal.core.errors import ValidationError
from vorpal.plateforme.control.models import Entreprise
from vorpal.plateforme.control.users import authenticate
from vorpal.plateforme.security import lockout, ratelimit
from vorpal.plateforme.security.lockout import LockoutPolicy, TooManyAttemptsError
from vorpal.plateforme.security.passwords import AuthenticationError, PasswordService
from vorpal.plateforme.security.ratelimit import BucketSpec
from vorpal.plateforme.security.sessions import (
    IssuedSession,
    SessionService,
    device_revoked_error,
    poste_revoked,
    register_device,
    require_membership,
)
from vorpal.plateforme.security.totp import (
    InvalidSecondFactorError,
    SecondFactorRequiredError,
    TotpService,
    has_active_factor,
    requires_enrollment,
)


@dataclass(frozen=True)
class LoginPolicy:
    address_bucket: BucketSpec = field(
        default_factory=lambda: BucketSpec(capacity=20, refill_per_second=1 / 3)
    )
    lockout: LockoutPolicy = field(default_factory=LockoutPolicy)


@dataclass(frozen=True)
class LoginResult:
    session: IssuedSession
    must_change_password: bool
    # B5 : le rôle exige la double authentification et aucun facteur n'est activé.
    must_enroll_2fa: bool = False


def login(
    db: Session,
    *,
    email: str,
    password: str,
    hasher: PasswordService,
    sessions: SessionService,
    adresse: str | None = None,
    user_agent: str | None = None,
    entreprise_id: str | None = None,
    device_id: str | None = None,
    trust_device: bool = False,
    previous_token: str | None = None,
    totp: TotpService | None = None,
    totp_code: str | None = None,
    policy: LoginPolicy | None = None,
    poste_id: str | None = None,
) -> LoginResult:
    pol = policy or LoginPolicy()
    now = sessions.clock()
    ident = lockout.normalize_identifier(email)
    if adresse is not None:
        decision = ratelimit.consume(db, f"login:ip:{adresse}", pol.address_bucket, now=now)
        db.commit()
        if not decision.allowed:
            raise TooManyAttemptsError(decision.retry_after)
    status = lockout.check(db, identifiant=ident, adresse=adresse, now=now, policy=pol.lockout)
    if status.blocked:
        raise TooManyAttemptsError(status.retry_after)
    try:
        user = authenticate(db, email, password, hasher=hasher)
    except AuthenticationError:
        lockout.record_attempt(db, identifiant=ident, adresse=adresse, success=False, now=now)
        db.commit()
        raise
    # B5 : avec un facteur actif, le succès n'est enregistré qu'après le second facteur ;
    # un code absent n'enregistre rien, un code faux compte comme un échec (force brute).
    if has_active_factor(db, user.id):
        if not totp_code:
            db.commit()
            raise SecondFactorRequiredError
        if totp is None or not totp.verify(db, user.id, totp_code):
            lockout.record_attempt(
                db, identifiant=ident, adresse=adresse, success=False, now=now
            )
            db.commit()
            raise InvalidSecondFactorError
    lockout.record_attempt(db, identifiant=ident, adresse=adresse, success=True, now=now)
    if previous_token:  # rotation à la connexion : l'ancien identifiant ne survit jamais
        sessions.revoke(db, previous_token)
    appareil_id = None
    # Après le mot de passe et le second facteur : l'état d'un poste n'est pas révélé avant.
    if poste_id and entreprise_id is None and poste_revoked(
        db, poste_id, user_id=user.id, entreprise_id=None
    ):
        db.commit()
        raise device_revoked_error()
    if entreprise_id is not None:
        try:
            require_membership(db, user.id, entreprise_id)
        except ValidationError:
            db.commit()
            raise
        if poste_id and poste_revoked(
            db, poste_id, user_id=user.id, entreprise_id=entreprise_id
        ):
            db.commit()
            raise device_revoked_error()
        company = db.get(Entreprise, entreprise_id)
        if trust_device and device_id and company is not None and company.appareils_confiance_autorises:
            appareil_id = register_device(db, user.id, device_id, now=now).id
    issued = sessions.issue(
        db,
        user_id=user.id,
        entreprise_id=entreprise_id,
        appareil_id=appareil_id,
        adresse=adresse,
        user_agent=user_agent,
        poste_id=poste_id,
    )
    must_change = user.mot_de_passe_temporaire
    must_enroll = entreprise_id is not None and requires_enrollment(db, user.id, entreprise_id)
    db.commit()
    return LoginResult(
        session=issued, must_change_password=must_change, must_enroll_2fa=must_enroll
    )
