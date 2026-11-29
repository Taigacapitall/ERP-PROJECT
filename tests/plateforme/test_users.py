"""Tests B3 : utilisateurs, authentification à temps constant, réinitialisation, activation."""

from __future__ import annotations

import logging
import time
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from vorpal.plateforme.control.models import Session as SessionModel
from vorpal.plateforme.control.models import Utilisateur
from vorpal.plateforme.control.users import (
    DuplicateEmailError,
    UserNotFoundError,
    authenticate,
    change_password,
    create_user,
    create_user_with_temporary_password,
    deactivate_user,
    reactivate_user,
    reset_password,
)
from vorpal.plateforme.security.passwords import (
    Argon2Params,
    AuthenticationError,
    PasswordPolicyError,
    PasswordService,
)

GOOD = "k7!rT9#wXz2$Qm4n"
NOW = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)


@pytest.fixture
def hasher() -> PasswordService:
    return PasswordService(params=Argon2Params(memory_kib=8, time_cost=1, parallelism=1))


def _user(db: Session, hasher: PasswordService, email: str = "Compta@Exemple.cd") -> Utilisateur:
    return create_user(db, email=email, nom="Compta", password=GOOD, hasher=hasher)


def _session_row(db: Session, user: Utilisateur, sid: str = "s1") -> SessionModel:
    row = SessionModel(
        id=sid,
        utilisateur_id=user.id,
        derniere_activite_le=NOW,
        expire_le=NOW + timedelta(hours=12),
    )
    db.add(row)
    db.flush()
    return row


def test_create_stores_only_hash_and_normalizes_email(db: Session, hasher: PasswordService) -> None:
    user = _user(db, hasher)
    assert user.email == "compta@exemple.cd" and user.actif and not user.mot_de_passe_temporaire
    stored = db.execute(text("SELECT mot_de_passe_hash FROM utilisateurs")).scalar_one()
    assert stored.startswith("$argon2id$") and GOOD not in stored


def test_duplicate_email_and_weak_password_refused(db: Session, hasher: PasswordService) -> None:
    _user(db, hasher)
    with pytest.raises(DuplicateEmailError):
        _user(db, hasher, email="COMPTA@exemple.cd")
    with pytest.raises(PasswordPolicyError):
        create_user(db, email="b@exemple.cd", nom="B", password="password", hasher=hasher)


def test_authenticate_success(db: Session, hasher: PasswordService) -> None:
    user = _user(db, hasher)
    assert authenticate(db, " COMPTA@exemple.cd ", GOOD, hasher=hasher).id == user.id


def test_failures_are_uniform_and_always_run_argon2(
    db: Session, hasher: PasswordService, monkeypatch: pytest.MonkeyPatch
) -> None:
    user = _user(db, hasher)
    off = _user(db, hasher, email="off@exemple.cd")
    deactivate_user(db, off.id, now=NOW)
    calls: list[int] = []
    original = hasher._argon_verify

    def spy(hashed: str, candidate: str) -> bool:
        calls.append(1)
        return original(hashed, candidate)

    monkeypatch.setattr(hasher, "_argon_verify", spy)
    attempts = [
        ("compta@exemple.cd", "mauvais-mot-de-passe"),  # mauvais mot de passe
        ("inconnu@exemple.cd", GOOD),  # compte inconnu
        ("off@exemple.cd", GOOD),  # compte désactivé (bon mot de passe)
        ("pas-un-email", GOOD),  # identifiant invalide
    ]
    messages = set()
    for email, password in attempts:
        before = len(calls)
        with pytest.raises(AuthenticationError) as exc:
            authenticate(db, email, password, hasher=hasher)
        messages.add((str(exc.value), exc.value.code))
        assert len(calls) == before + 1, email
    assert len(messages) == 1
    assert user.actif


def test_verification_time_is_comparable_for_unknown_and_wrong(db: Session) -> None:
    slow = PasswordService(params=Argon2Params(memory_kib=19456, time_cost=2, parallelism=1))
    _user(db, slow)

    def best(email: str) -> float:
        runs = []
        for _ in range(7):
            start = time.perf_counter()
            with pytest.raises(AuthenticationError):
                authenticate(db, email, "mauvais-mot-de-passe", hasher=slow)
            runs.append(time.perf_counter() - start)
        return min(runs)

    ratio = best("inconnu@exemple.cd") / best("compta@exemple.cd")
    assert 0.5 < ratio < 2.0


def test_rehash_on_login_when_params_changed(db: Session, hasher: PasswordService) -> None:
    user = _user(db, hasher)
    old_hash = user.mot_de_passe_hash
    newer = PasswordService(params=Argon2Params(memory_kib=16, time_cost=1, parallelism=1))
    authenticate(db, "compta@exemple.cd", GOOD, hasher=newer)
    assert user.mot_de_passe_hash != old_hash
    assert newer.verify(user.mot_de_passe_hash or "", GOOD)
    assert not newer.needs_rehash(user.mot_de_passe_hash or "")


def test_temporary_password_flow(db: Session, hasher: PasswordService) -> None:
    user = _user(db, hasher)
    _session_row(db, user)
    temp = reset_password(db, user.id, hasher=hasher, now=NOW)
    assert len(temp) == 8 and user.mot_de_passe_temporaire
    assert db.get(SessionModel, "s1").revoque_le is not None  # type: ignore[union-attr]
    with pytest.raises(AuthenticationError):
        authenticate(db, user.email, GOOD, hasher=hasher)
    logged = authenticate(db, user.email, temp, hasher=hasher)
    assert logged.mot_de_passe_temporaire  # l'appelant impose le changement
    change_password(db, user.id, "nouveau-mdp-Z8#q", hasher=hasher, now=NOW)
    assert not user.mot_de_passe_temporaire
    authenticate(db, user.email, "nouveau-mdp-Z8#q", hasher=hasher)


def test_create_with_temporary_password(db: Session, hasher: PasswordService) -> None:
    user, temp = create_user_with_temporary_password(
        db, email="n@exemple.cd", nom="N", hasher=hasher
    )
    assert user.mot_de_passe_temporaire
    assert authenticate(db, "n@exemple.cd", temp, hasher=hasher).id == user.id


def test_change_password_applies_policy_and_revokes_sessions(
    db: Session, hasher: PasswordService
) -> None:
    user = _user(db, hasher)
    _session_row(db, user)
    with pytest.raises(PasswordPolicyError):
        change_password(db, user.id, "court", hasher=hasher)
    with pytest.raises(PasswordPolicyError):
        change_password(db, user.id, user.email, hasher=hasher)
    assert db.get(SessionModel, "s1").revoque_le is None  # type: ignore[union-attr]
    change_password(db, user.id, "autre-mdp-V5#xw", hasher=hasher, now=NOW)
    assert db.get(SessionModel, "s1").revoque_le is not None  # type: ignore[union-attr]


def test_disabled_account_refused_sessions_revoked_then_reactivated(
    db: Session, hasher: PasswordService
) -> None:
    user = _user(db, hasher)
    _session_row(db, user)
    _session_row(db, user, "s2")
    deactivate_user(db, user.id, now=NOW)
    rows = db.scalars(select(SessionModel)).all()
    assert rows and all(r.revoque_le is not None for r in rows)
    with pytest.raises(AuthenticationError):
        authenticate(db, user.email, GOOD, hasher=hasher)
    reactivate_user(db, user.id)
    assert authenticate(db, user.email, GOOD, hasher=hasher).id == user.id


def test_unknown_user_id(db: Session, hasher: PasswordService) -> None:
    for call in (
        lambda: deactivate_user(db, "absent"),
        lambda: reactivate_user(db, "absent"),
        lambda: reset_password(db, "absent", hasher=hasher),
    ):
        with pytest.raises(UserNotFoundError):
            call()


def test_no_plaintext_in_logs_or_errors(
    db: Session, hasher: PasswordService, caplog: pytest.LogCaptureFixture
) -> None:
    secret = "Qz8#journal-secret-Lm"
    errors: list[Any] = []
    with caplog.at_level(logging.DEBUG):
        user = create_user(db, email="j@exemple.cd", nom="J", password=secret, hasher=hasher)
        authenticate(db, "j@exemple.cd", secret, hasher=hasher)
        for bad in (secret + "x", secret.upper()):
            try:
                authenticate(db, "j@exemple.cd", bad, hasher=hasher)
            except AuthenticationError as exc:
                errors.append(exc)
    assert secret not in caplog.text
    assert all(secret not in str(e) and secret not in repr(e) for e in errors)
    assert secret not in repr(user) and secret not in (user.mot_de_passe_hash or "")
