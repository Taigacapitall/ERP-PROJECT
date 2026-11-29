"""Tests B4 : sessions (fixation, rejeu, expiration, révocation), appareils de confiance, cookie."""

from __future__ import annotations

from datetime import datetime
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from tests.plateforme.conftest import GOOD_PASSWORD, FakeClock, World
from vorpal.core.errors import ValidationError
from vorpal.plateforme.control.models import Entreprise
from vorpal.plateforme.control.models import Session as SessionModel
from vorpal.plateforme.control.users import deactivate_user
from vorpal.plateforme.security.clock import as_utc
from vorpal.plateforme.security.csrf import verify_csrf
from vorpal.plateforme.security.login import LoginResult, login
from vorpal.plateforme.security.passwords import PasswordService
from vorpal.plateforme.security.sessions import (
    SessionService,
    cookie_attributes,
    hash_token,
    revoke_device,
    set_company_trusted_devices,
    set_cookie_header,
)


def _login(
    db: Session, w: World, h: PasswordService, s: SessionService, **kw: Any
) -> LoginResult:
    return login(db, email=w.user.email, password=GOOD_PASSWORD, hasher=h, sessions=s, **kw)


def test_session_id_is_256_bits_and_only_its_hash_is_stored(
    db: Session, world: World, sessions: SessionService
) -> None:
    issued = sessions.issue(db, user_id=world.user.id)
    assert len(issued.token) >= 43  # token_urlsafe(32) = 256 bits
    row = db.scalars(select(SessionModel)).one()
    assert row.id == hash_token(issued.token) != issued.token
    assert issued.token not in repr(row.__dict__)
    assert verify_csrf(issued.token, issued.csrf_token)


def test_validate_rejects_unknown_and_empty(db: Session, sessions: SessionService) -> None:
    assert sessions.validate(db, None) is None
    assert sessions.validate(db, "") is None
    assert sessions.validate(db, "x" * 43) is None
    assert sessions.validate(db, "x" * 500) is None


def test_session_fixation_login_never_adopts_or_keeps_previous_id(
    db: Session, world: World, hasher: PasswordService, sessions: SessionService
) -> None:
    fixed = "identifiant-impose-par-l-attaquant-0123456789"
    assert sessions.validate(db, fixed) is None
    old = sessions.issue(db, user_id=world.user.id).token
    result = _login(db, world, hasher, sessions, previous_token=old)
    new = result.session.token
    assert new != old and new != fixed
    assert sessions.validate(db, old) is None  # rotation à la connexion
    assert sessions.validate(db, fixed) is None
    assert sessions.validate(db, new) is not None


def test_replay_after_revocation_and_rotation(
    db: Session, world: World, sessions: SessionService
) -> None:
    token = sessions.issue(db, user_id=world.user.id, entreprise_id=world.entreprise.id).token
    rotated = sessions.rotate(db, token)
    assert rotated is not None and sessions.validate(db, token) is None
    assert sessions.validate(db, rotated.token) is not None
    assert sessions.revoke(db, rotated.token)
    assert sessions.validate(db, rotated.token) is None
    assert sessions.rotate(db, rotated.token) is None  # rejeu refusé
    assert not sessions.revoke(db, rotated.token)


def test_rotate_to_another_company_needs_membership(
    db: Session, world: World, sessions: SessionService
) -> None:
    other = Entreprise(slug="autre", nom="Autre", statut="active")
    db.add(other)
    db.flush()
    token = sessions.issue(db, user_id=world.user.id, entreprise_id=world.entreprise.id).token
    with pytest.raises(ValidationError):
        sessions.rotate(db, token, entreprise_id=other.id)
    assert sessions.validate(db, token) is not None  # l'ancienne session reste valable


def test_idle_expiry_30_minutes_with_injected_clock(
    db: Session, world: World, sessions: SessionService, clock: FakeClock
) -> None:
    token = sessions.issue(db, user_id=world.user.id).token
    clock.advance(minutes=29)
    assert sessions.validate(db, token) is not None  # prolonge l'activité
    clock.advance(minutes=29)
    assert sessions.validate(db, token) is not None
    clock.advance(minutes=31)
    assert sessions.validate(db, token) is None


def test_absolute_expiry_12_hours_even_when_active(
    db: Session, world: World, sessions: SessionService, clock: FakeClock
) -> None:
    token = sessions.issue(db, user_id=world.user.id).token
    for _ in range(24):  # activité toutes les 29 minutes jusqu'à 11 h 36
        clock.advance(minutes=29)
        assert sessions.validate(db, token) is not None
    clock.advance(minutes=29)  # 12 h 05 : actif récemment, mais durée absolue dépassée
    assert sessions.validate(db, token) is None


def test_activity_is_written_only_after_touch_interval(
    db: Session, world: World, sessions: SessionService, clock: FakeClock
) -> None:
    token = sessions.issue(db, user_id=world.user.id).token
    key = hash_token(token)

    def last_activity() -> datetime:
        row = db.get(SessionModel, key, populate_existing=True)
        assert row is not None
        return as_utc(row.derniere_activite_le)

    start = last_activity()
    clock.advance(seconds=30)
    sessions.validate(db, token)
    assert last_activity() == start
    clock.advance(seconds=31)
    sessions.validate(db, token)
    assert last_activity() > start


def test_disabled_user_session_refused(
    db: Session, world: World, sessions: SessionService, clock: FakeClock
) -> None:
    token = sessions.issue(db, user_id=world.user.id).token
    deactivate_user(db, world.user.id, now=clock())
    assert sessions.validate(db, token) is None
    # défense en profondeur : même sans révocation explicite
    world.user.actif = True
    other = sessions.issue(db, user_id=world.user.id).token
    world.user.actif = False
    db.flush()
    assert sessions.validate(db, other) is None


def test_trusted_device_30_days_revocable_and_company_switch(
    db: Session, world: World, hasher: PasswordService, sessions: SessionService, clock: FakeClock
) -> None:
    kw = {"entreprise_id": world.entreprise.id, "device_id": "device-abc-12345", "trust_device": True}
    first = _login(db, world, hasher, sessions, **kw).session
    assert first.trusted and first.max_age_seconds == 30 * 86400
    clock.advance(days=20)
    assert sessions.validate(db, first.token) is not None
    assert revoke_device(db, world.user.id, "device-abc-12345", now=clock())
    assert sessions.validate(db, first.token) is None  # révocation immédiate
    second = _login(db, world, hasher, sessions, **kw).session  # nouvelle saisie du mot de passe
    assert sessions.validate(db, second.token) is not None
    set_company_trusted_devices(db, world.entreprise.id, False, now=clock())
    assert sessions.validate(db, second.token) is None
    third = _login(db, world, hasher, sessions, **kw).session
    assert not third.trusted and third.max_age_seconds == 12 * 3600  # réglage d'entreprise respecté
    clock.advance(days=31)
    assert sessions.validate(db, third.token) is None


def test_trusted_session_expires_after_30_days(
    db: Session, world: World, hasher: PasswordService, sessions: SessionService, clock: FakeClock
) -> None:
    kw = {"entreprise_id": world.entreprise.id, "device_id": "device-abc-12345", "trust_device": True}
    token = _login(db, world, hasher, sessions, **kw).session.token
    clock.advance(days=29)
    assert sessions.validate(db, token) is not None
    clock.advance(days=2)
    assert sessions.validate(db, token) is None


def test_invalid_device_id_and_foreign_company_refused(
    db: Session, world: World, hasher: PasswordService, sessions: SessionService
) -> None:
    with pytest.raises(ValidationError):
        _login(db, world, hasher, sessions, entreprise_id="inconnue", device_id="x", trust_device=True)
    with pytest.raises(ValidationError):
        _login(
            db, world, hasher, sessions,
            entreprise_id=world.entreprise.id, device_id="mauvais id !", trust_device=True,
        )


def test_cookie_attributes_and_header() -> None:
    attrs = cookie_attributes(3600)
    assert attrs["key"].startswith("__Host-") and attrs["secure"] and attrs["httponly"]
    assert attrs["samesite"] == "lax" and attrs["path"] == "/" and "domain" not in attrs
    header = set_cookie_header("tok", 3600)
    for part in ("__Host-", "Secure", "HttpOnly", "SameSite=Lax", "Path=/", "Max-Age=3600"):
        assert part in header
    assert "Domain" not in header
