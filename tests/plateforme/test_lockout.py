"""Tests B4 : force brute (5 échecs, blocage progressif, déblocage, remise à zéro, uniformité)."""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from tests.plateforme.conftest import GOOD_PASSWORD, FakeClock, World
from vorpal.plateforme.control.models import TentativeConnexion
from vorpal.plateforme.security.lockout import TooManyAttemptsError
from vorpal.plateforme.security.login import LoginPolicy, LoginResult, login
from vorpal.plateforme.security.passwords import AuthenticationError, PasswordService
from vorpal.plateforme.security.ratelimit import BucketSpec
from vorpal.plateforme.security.sessions import SessionService

VICTIM = "a@exemple.cd"


def _try(
    db: Session, h: PasswordService, s: SessionService, email: str, password: str, ip: str, **kw: Any
) -> LoginResult:
    return login(db, email=email, password=password, hasher=h, sessions=s, adresse=ip, **kw)


def _fail(db: Session, h: PasswordService, s: SessionService, email: str, ip: str) -> None:
    with pytest.raises(AuthenticationError):
        _try(db, h, s, email, "mauvais-mot-de-passe", ip)


def test_five_failures_then_progressive_blocks(
    db: Session, world: World, hasher: PasswordService, sessions: SessionService, clock: FakeClock
) -> None:
    for minutes in (1, 5, 15, 60, 60):
        for _ in range(5):
            _fail(db, hasher, sessions, VICTIM, "10.0.0.1")
        with pytest.raises(TooManyAttemptsError) as exc:  # même avec le bon mot de passe
            _try(db, hasher, sessions, VICTIM, GOOD_PASSWORD, "10.0.0.1")
        assert exc.value.retry_after_seconds == minutes * 60
        clock.advance(minutes=minutes, seconds=1)


def test_unblock_after_delay_and_success_resets_counter(
    db: Session, world: World, hasher: PasswordService, sessions: SessionService, clock: FakeClock
) -> None:
    for _ in range(5):
        _fail(db, hasher, sessions, VICTIM, "10.0.0.1")
    with pytest.raises(TooManyAttemptsError):
        _try(db, hasher, sessions, VICTIM, GOOD_PASSWORD, "10.0.0.1")
    clock.advance(seconds=61)
    assert _try(db, hasher, sessions, VICTIM, GOOD_PASSWORD, "10.0.0.1").session.token
    for _ in range(4):  # compteur remis à zéro : 4 échecs ne bloquent pas
        _fail(db, hasher, sessions, VICTIM, "10.0.0.1")
    assert _try(db, hasher, sessions, VICTIM, GOOD_PASSWORD, "10.0.0.1").session.token


def test_unknown_account_is_locked_and_answered_like_a_real_one(
    db: Session, world: World, hasher: PasswordService, sessions: SessionService
) -> None:
    errors = []
    for k, email in enumerate((VICTIM, "inconnu@exemple.cd")):
        for _ in range(5):  # une adresse distincte par compte : seul le blocage du compte joue
            with pytest.raises(AuthenticationError) as auth:
                _try(db, hasher, sessions, email, "mauvais-mot-de-passe", f"10.0.{k}.1")
            errors.append((str(auth.value), auth.value.code))
        with pytest.raises(TooManyAttemptsError) as exc:
            _try(db, hasher, sessions, email, GOOD_PASSWORD, "10.0.0.2")
        errors.append((str(exc.value), exc.value.code, exc.value.retry_after_seconds))
    assert len(set(errors[:5] + errors[6:11])) == 1  # échecs identiques
    assert errors[5] == errors[11]  # blocages identiques, compte réel ou non


def test_address_block_is_distinct_from_account_block(
    db: Session, world: World, hasher: PasswordService, sessions: SessionService
) -> None:
    for i in range(5):  # un attaquant essaie 5 comptes différents depuis la même adresse
        _fail(db, hasher, sessions, f"cible{i}@exemple.cd", "6.6.6.6")
    with pytest.raises(TooManyAttemptsError):
        _try(db, hasher, sessions, VICTIM, GOOD_PASSWORD, "6.6.6.6")  # l'adresse est bloquée
    ok = _try(db, hasher, sessions, VICTIM, GOOD_PASSWORD, "10.0.0.9")  # le compte, lui, ne l'est pas
    assert ok.session.token


def test_account_block_applies_from_any_address(
    db: Session, world: World, hasher: PasswordService, sessions: SessionService
) -> None:
    for i in range(5):
        _fail(db, hasher, sessions, VICTIM, f"7.7.7.{i}")
    with pytest.raises(TooManyAttemptsError):
        _try(db, hasher, sessions, VICTIM, GOOD_PASSWORD, "10.0.0.9")


def test_login_history_records_successes_and_failures(
    db: Session, world: World, hasher: PasswordService, sessions: SessionService
) -> None:
    _fail(db, hasher, sessions, VICTIM, "10.0.0.1")
    _try(db, hasher, sessions, VICTIM, GOOD_PASSWORD, "10.0.0.2")
    rows = db.scalars(select(TentativeConnexion).order_by(TentativeConnexion.id)).all()
    assert [(r.identifiant, r.adresse_ip, r.reussie) for r in rows] == [
        (VICTIM, "10.0.0.1", False),
        (VICTIM, "10.0.0.2", True),
    ]


def test_rate_limit_per_address_applies_before_authentication(
    db: Session, world: World, hasher: PasswordService, sessions: SessionService
) -> None:
    policy = LoginPolicy(address_bucket=BucketSpec(capacity=3, refill_per_second=0.0))
    for _ in range(3):
        with pytest.raises(AuthenticationError):
            _try(db, hasher, sessions, VICTIM, "mauvais-mot-de-passe", "9.9.9.9", policy=policy)
    with pytest.raises(TooManyAttemptsError):
        _try(db, hasher, sessions, VICTIM, GOOD_PASSWORD, "9.9.9.9", policy=policy)
    assert _try(db, hasher, sessions, VICTIM, GOOD_PASSWORD, "9.9.9.8", policy=policy).session.token


def test_temporary_password_flag_is_returned(
    db: Session, world: World, hasher: PasswordService, sessions: SessionService
) -> None:
    world.user.mot_de_passe_temporaire = True
    result = _try(db, hasher, sessions, VICTIM, GOOD_PASSWORD, "10.0.0.1")
    assert result.must_change_password
