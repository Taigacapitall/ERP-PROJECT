"""Tests B5 : TOTP (RFC 6238), anti-rejeu, codes de secours, enrôlement, connexion avec 2FA."""

from __future__ import annotations

import base64
import re
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from tests.plateforme.conftest import GOOD_PASSWORD, FakeClock, World
from vorpal.plateforme.control.models import (
    Appartenance,
    CodeSecours,
    Entreprise,
    FacteurTotp,
    Role,
    TentativeConnexion,
)
from vorpal.plateforme.control.models import Session as SessionModel
from vorpal.plateforme.control.users import create_user
from vorpal.plateforme.security.lockout import TooManyAttemptsError
from vorpal.plateforme.security.login import LoginResult, login
from vorpal.plateforme.security.passwords import PasswordService
from vorpal.plateforme.security.secrets import (
    KeyRing,
    SecretBox,
    SecretDecryptionError,
    generate_master_key,
)
from vorpal.plateforme.security.sessions import SessionService
from vorpal.plateforme.security.totp import (
    BACKUP_CODE_COUNT,
    InvalidSecondFactorError,
    SecondFactorRequiredError,
    TotpAlreadyEnrolledError,
    TotpError,
    TotpService,
    generate_backup_code,
    generate_secret,
    has_active_factor,
    hash_backup_code,
    hotp,
    looks_like_backup_code,
    match_step,
    normalize_backup_code,
    provisioning_uri,
    requires_enrollment,
    step_of,
    totp_code,
)

RFC_KEY = b"12345678901234567890"
RFC_SECRET = base64.b32encode(RFC_KEY).decode("ascii")
SECRET = "JBSWY3DPEHPK3PXP"
NOW = datetime(2026, 11, 29, 12, 0, 0, tzinfo=UTC)


# -- Fonctions pures --------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("seconds", "expected"),
    [
        (59, "94287082"),
        (1111111109, "07081804"),
        (1111111111, "14050471"),
        (1234567890, "89005924"),
        (2000000000, "69279037"),
        (20000000000, "65353130"),
    ],
)
def test_rfc6238_sha1_test_vectors(seconds: int, expected: str) -> None:
    assert hotp(RFC_KEY, seconds // 30, digits=8) == expected


def test_six_digit_code_is_the_last_six_digits_of_the_rfc_vector() -> None:
    assert totp_code(RFC_SECRET, datetime.fromtimestamp(59, UTC)) == "287082"


def test_generate_secret_is_160_bits_base32_and_random() -> None:
    first, second = generate_secret(), generate_secret()
    assert first != second
    assert len(first) == 32
    assert re.fullmatch(r"[A-Z2-7]{32}", first)


@pytest.mark.parametrize("offset", [-1, 0, 1])
def test_clock_drift_of_one_step_is_accepted(offset: int) -> None:
    current = step_of(NOW)
    code = hotp(base64.b32decode(SECRET), current + offset)
    assert match_step(SECRET, code, NOW) == current + offset


@pytest.mark.parametrize("offset", [-2, 2, -10, 10])
def test_drift_beyond_one_step_is_refused(offset: int) -> None:
    code = hotp(base64.b32decode(SECRET), step_of(NOW) + offset)
    assert match_step(SECRET, code, NOW) is None


def test_a_step_already_used_or_older_is_refused() -> None:
    current = step_of(NOW)
    code = totp_code(SECRET, NOW)
    assert match_step(SECRET, code, NOW, min_step=current) is None
    assert match_step(SECRET, code, NOW, min_step=current + 1) is None
    assert match_step(SECRET, code, NOW, min_step=current - 1) == current


def test_code_with_a_space_is_tolerated() -> None:
    code = totp_code(SECRET, NOW)
    assert match_step(SECRET, f"{code[:3]} {code[3:]}", NOW) == step_of(NOW)


@pytest.mark.parametrize("bad", ["", " ", "12345", "1234567", "abcdef", "12345a", "\u0661\u0662\u0663\u0664\u0665\u0666",
                                 "\uff11\uff12\uff13\uff14\uff15\uff16"])
def test_malformed_codes_are_refused(bad: str) -> None:
    assert match_step(SECRET, bad, NOW) is None


def test_provisioning_uri() -> None:
    uri = provisioning_uri(SECRET, "a@exemple.cd")
    assert uri.startswith("otpauth://totp/Vorpal:a%40exemple.cd?")
    assert f"secret={SECRET}" in uri
    assert "issuer=Vorpal" in uri
    assert "algorithm=SHA1" in uri
    assert "digits=6" in uri
    assert "period=30" in uri


def test_backup_code_format_and_alphabet() -> None:
    for _ in range(50):
        code = generate_backup_code()
        assert re.fullmatch(r"[A-Z2-9]{4}(-[A-Z2-9]{4}){3}", code)
        assert not set("01IO") & set(code)
        assert looks_like_backup_code(normalize_backup_code(code))


def test_backup_code_normalization_and_hash() -> None:
    code = "ABCD-EFGH-JKLM-NPQR"
    assert normalize_backup_code(" abcd-efgh jklm-npqr ") == "ABCDEFGHJKLMNPQR"
    assert hash_backup_code("u1", "ABCDEFGHJKLMNPQR") == hash_backup_code(
        "u1", normalize_backup_code(code)
    )
    assert hash_backup_code("u1", "ABCDEFGHJKLMNPQR") != hash_backup_code("u2", "ABCDEFGHJKLMNPQR")
    assert len(hash_backup_code("u1", "ABCDEFGHJKLMNPQR")) == 64


@pytest.mark.parametrize("not_backup", ["123456", "ABCD", "", "ABCDEFGHJKLMNPQ0", "ABCDEFGHJKLMNPQRS"])
def test_totp_codes_and_garbage_are_not_backup_codes(not_backup: str) -> None:
    assert not looks_like_backup_code(normalize_backup_code(not_backup))


# -- Base de contrôle (SQLite et PostgreSQL) -----------------------------------------------------
@pytest.fixture
def box() -> SecretBox:
    return SecretBox(KeyRing.from_entries([generate_master_key("k1")]))


@pytest.fixture
def service(box: SecretBox, clock: FakeClock) -> TotpService:
    return TotpService(box, clock=clock)


def _enroll(
    db: Session, world: World, service: TotpService, clock: FakeClock
) -> tuple[str, list[str]]:
    enrollment = service.begin_enrollment(db, world.user)
    codes = service.confirm_enrollment(db, world.user.id, totp_code(enrollment.secret, clock()))
    return enrollment.secret, codes


def _wrong_code(secret: str, clock: FakeClock) -> str:
    near = {totp_code(secret, clock() + timedelta(seconds=30 * k)) for k in range(-3, 4)}
    return next(f"{n:06d}" for n in range(1000) if f"{n:06d}" not in near)


def test_begin_enrollment_stores_an_encrypted_inactive_secret(
    db: Session, world: World, service: TotpService, box: SecretBox
) -> None:
    enrollment = service.begin_enrollment(db, world.user)
    factor = db.get(FacteurTotp, world.user.id)
    assert factor is not None
    assert factor.actif is False
    assert enrollment.secret not in factor.secret_chiffre
    assert box.decrypt_text(factor.secret_chiffre, f"totp:{world.user.id}") == enrollment.secret
    assert enrollment.uri.startswith("otpauth://totp/Vorpal:")
    assert enrollment.secret in enrollment.uri
    assert not has_active_factor(db, world.user.id)


def test_secret_is_bound_to_its_user(
    db: Session, world: World, service: TotpService, box: SecretBox
) -> None:
    service.begin_enrollment(db, world.user)
    factor = db.get(FacteurTotp, world.user.id)
    assert factor is not None
    with pytest.raises(SecretDecryptionError):  # contexte d'authentification différent
        box.decrypt_text(factor.secret_chiffre, "totp:autre-utilisateur")


def test_confirmation_with_a_wrong_code_keeps_the_factor_inactive(
    db: Session, world: World, service: TotpService, clock: FakeClock
) -> None:
    enrollment = service.begin_enrollment(db, world.user)
    with pytest.raises(InvalidSecondFactorError):
        service.confirm_enrollment(db, world.user.id, _wrong_code(enrollment.secret, clock))
    assert not has_active_factor(db, world.user.id)
    assert db.scalar(select(func.count()).select_from(CodeSecours)) == 0


def test_confirmation_without_enrollment_is_refused(
    db: Session, world: World, service: TotpService
) -> None:
    with pytest.raises(TotpError):
        service.confirm_enrollment(db, world.user.id, "123456")


def test_confirmation_activates_and_returns_ten_unique_backup_codes(
    db: Session, world: World, service: TotpService, clock: FakeClock
) -> None:
    _, codes = _enroll(db, world, service, clock)
    assert has_active_factor(db, world.user.id)
    assert len(codes) == len(set(codes)) == BACKUP_CODE_COUNT == 10
    assert service.remaining_backup_codes(db, world.user.id) == 10


def test_backup_codes_are_stored_hashed_only(
    db: Session, world: World, service: TotpService, clock: FakeClock
) -> None:
    _, codes = _enroll(db, world, service, clock)
    stored = {row.code_hash for row in db.scalars(select(CodeSecours))}
    assert len(stored) == 10
    for code in codes:
        normalized = normalize_backup_code(code)
        assert normalized not in stored
        assert code not in stored
        assert hash_backup_code(world.user.id, normalized) in stored


def test_begin_enrollment_twice_replaces_the_pending_secret(
    db: Session, world: World, service: TotpService
) -> None:
    first = service.begin_enrollment(db, world.user)
    second = service.begin_enrollment(db, world.user)
    assert first.secret != second.secret
    assert db.scalar(select(func.count()).select_from(FacteurTotp)) == 1


def test_begin_enrollment_when_already_active_is_refused(
    db: Session, world: World, service: TotpService, clock: FakeClock
) -> None:
    _enroll(db, world, service, clock)
    with pytest.raises(TotpAlreadyEnrolledError):
        service.begin_enrollment(db, world.user)


def test_verify_without_factor_or_with_pending_factor_is_false(
    db: Session, world: World, service: TotpService, clock: FakeClock
) -> None:
    assert service.verify(db, world.user.id, "123456") is False
    enrollment = service.begin_enrollment(db, world.user)
    assert service.verify(db, world.user.id, totp_code(enrollment.secret, clock())) is False


def test_a_code_cannot_be_reused_not_even_the_enrollment_code(
    db: Session, world: World, service: TotpService, clock: FakeClock
) -> None:
    secret, _ = _enroll(db, world, service, clock)
    assert service.verify(db, world.user.id, totp_code(secret, clock())) is False  # même étape
    clock.advance(seconds=30)
    code = totp_code(secret, clock())
    assert service.verify(db, world.user.id, code) is True
    assert service.verify(db, world.user.id, code) is False  # rejeu
    clock.advance(seconds=30)
    assert service.verify(db, world.user.id, totp_code(secret, clock())) is True


def test_an_earlier_step_cannot_be_replayed_after_a_later_one(
    db: Session, world: World, service: TotpService, clock: FakeClock
) -> None:
    secret, _ = _enroll(db, world, service, clock)
    clock.advance(seconds=90)
    earlier = totp_code(secret, clock() - timedelta(seconds=30))
    later = totp_code(secret, clock())
    assert service.verify(db, world.user.id, later) is True
    assert service.verify(db, world.user.id, earlier) is False


@pytest.mark.parametrize("offset", [-1, 1])
def test_clock_drift_of_one_step_is_accepted_by_the_service(
    db: Session, world: World, service: TotpService, clock: FakeClock, offset: int
) -> None:
    secret, _ = _enroll(db, world, service, clock)
    clock.advance(seconds=90)
    code = totp_code(secret, clock() + timedelta(seconds=30 * offset))
    assert service.verify(db, world.user.id, code) is True


def test_drift_of_two_steps_is_refused_by_the_service(
    db: Session, world: World, service: TotpService, clock: FakeClock
) -> None:
    secret, _ = _enroll(db, world, service, clock)
    clock.advance(seconds=90)
    assert service.verify(db, world.user.id, totp_code(secret, clock() + timedelta(seconds=60))) is False


def test_wrong_code_is_refused(
    db: Session, world: World, service: TotpService, clock: FakeClock
) -> None:
    secret, _ = _enroll(db, world, service, clock)
    clock.advance(seconds=30)
    assert service.verify(db, world.user.id, _wrong_code(secret, clock)) is False


def test_backup_code_is_single_use_and_format_tolerant(
    db: Session, world: World, service: TotpService, clock: FakeClock
) -> None:
    _, codes = _enroll(db, world, service, clock)
    assert service.verify(db, world.user.id, codes[0].lower().replace("-", " ")) is True
    assert service.verify(db, world.user.id, codes[0]) is False
    assert service.remaining_backup_codes(db, world.user.id) == 9
    assert service.verify(db, world.user.id, codes[1]) is True
    assert service.remaining_backup_codes(db, world.user.id) == 8


def test_unknown_backup_code_is_refused(
    db: Session, world: World, service: TotpService, clock: FakeClock
) -> None:
    _, codes = _enroll(db, world, service, clock)
    other = next(c for c in (generate_backup_code() for _ in range(5)) if c not in codes)
    assert service.verify(db, world.user.id, other) is False
    assert service.remaining_backup_codes(db, world.user.id) == 10


def test_regenerate_invalidates_old_codes(
    db: Session, world: World, service: TotpService, clock: FakeClock
) -> None:
    _, old = _enroll(db, world, service, clock)
    new = service.regenerate_backup_codes(db, world.user.id)
    assert len(new) == 10
    assert not set(new) & set(old)
    assert service.verify(db, world.user.id, old[0]) is False
    assert service.verify(db, world.user.id, new[0]) is True


def test_regenerate_requires_an_active_factor(
    db: Session, world: World, service: TotpService
) -> None:
    with pytest.raises(TotpError):
        service.regenerate_backup_codes(db, world.user.id)


def test_disable_removes_everything_and_allows_a_new_enrollment(
    db: Session, world: World, service: TotpService, clock: FakeClock
) -> None:
    _, codes = _enroll(db, world, service, clock)
    service.disable(db, world.user.id)
    assert not has_active_factor(db, world.user.id)
    assert db.scalar(select(func.count()).select_from(CodeSecours)) == 0
    assert service.verify(db, world.user.id, codes[0]) is False
    assert service.begin_enrollment(db, world.user).secret


def test_two_users_have_independent_factors_and_backup_codes(
    db: Session, world: World, service: TotpService, clock: FakeClock, hasher: PasswordService
) -> None:
    other = create_user(db, email="b@exemple.cd", nom="B", password=GOOD_PASSWORD, hasher=hasher)
    _, mine = _enroll(db, world, service, clock)
    enrollment = service.begin_enrollment(db, other)
    service.confirm_enrollment(db, other.id, totp_code(enrollment.secret, clock()))
    assert service.verify(db, other.id, mine[0]) is False
    assert service.verify(db, world.user.id, mine[0]) is True


# -- 2FA exigée par le rôle ----------------------------------------------------------------------
def _role_of(db: Session) -> Role:
    return db.scalars(select(Role)).one()


def test_role_without_requirement_never_requires_enrollment(db: Session, world: World) -> None:
    assert requires_enrollment(db, world.user.id, world.entreprise.id) is False


def test_role_requiring_2fa_requires_enrollment_until_a_factor_is_active(
    db: Session, world: World, service: TotpService, clock: FakeClock
) -> None:
    _role_of(db).exige_2fa = True
    db.flush()
    assert requires_enrollment(db, world.user.id, world.entreprise.id) is True
    service.begin_enrollment(db, world.user)
    assert requires_enrollment(db, world.user.id, world.entreprise.id) is True  # non confirmé
    _enroll(db, world, service, clock)
    assert requires_enrollment(db, world.user.id, world.entreprise.id) is False


def test_requirement_does_not_apply_to_another_company_or_inactive_membership(
    db: Session, world: World
) -> None:
    _role_of(db).exige_2fa = True
    other = Entreprise(slug="autre", nom="Autre", statut="active")
    db.add(other)
    db.flush()
    assert requires_enrollment(db, world.user.id, other.id) is False
    membership = db.scalars(select(Appartenance)).one()
    membership.actif = False
    db.flush()
    assert requires_enrollment(db, world.user.id, world.entreprise.id) is False


# -- Connexion avec second facteur ---------------------------------------------------------------
def _login(
    db: Session,
    w: World,
    h: PasswordService,
    s: SessionService,
    t: TotpService | None,
    **kw: Any,
) -> LoginResult:
    return login(
        db, email=w.user.email, password=GOOD_PASSWORD, hasher=h, sessions=s, totp=t, **kw
    )


def _sessions_count(db: Session) -> int:
    return int(db.scalar(select(func.count()).select_from(SessionModel)) or 0)


def test_login_without_factor_is_unchanged(
    db: Session, world: World, hasher: PasswordService, sessions: SessionService,
    service: TotpService,
) -> None:
    result = _login(db, world, hasher, sessions, service)
    assert result.must_enroll_2fa is False
    assert _sessions_count(db) == 1


def test_login_with_active_factor_requires_a_code_and_issues_no_session(
    db: Session, world: World, hasher: PasswordService, sessions: SessionService,
    service: TotpService, clock: FakeClock,
) -> None:
    _enroll(db, world, service, clock)
    with pytest.raises(SecondFactorRequiredError):
        _login(db, world, hasher, sessions, service)
    assert _sessions_count(db) == 0


def test_login_with_a_valid_code_issues_a_session(
    db: Session, world: World, hasher: PasswordService, sessions: SessionService,
    service: TotpService, clock: FakeClock,
) -> None:
    secret, _ = _enroll(db, world, service, clock)
    clock.advance(seconds=60)
    result = _login(db, world, hasher, sessions, service, totp_code=totp_code(secret, clock()))
    assert result.session.token
    assert _sessions_count(db) == 1


def test_login_with_a_backup_code_works_once(
    db: Session, world: World, hasher: PasswordService, sessions: SessionService,
    service: TotpService, clock: FakeClock,
) -> None:
    _, codes = _enroll(db, world, service, clock)
    _login(db, world, hasher, sessions, service, totp_code=codes[0])
    with pytest.raises(InvalidSecondFactorError):
        _login(db, world, hasher, sessions, service, totp_code=codes[0])


def test_login_with_a_replayed_code_is_refused(
    db: Session, world: World, hasher: PasswordService, sessions: SessionService,
    service: TotpService, clock: FakeClock,
) -> None:
    secret, _ = _enroll(db, world, service, clock)
    clock.advance(seconds=60)
    code = totp_code(secret, clock())
    _login(db, world, hasher, sessions, service, totp_code=code)
    with pytest.raises(InvalidSecondFactorError):
        _login(db, world, hasher, sessions, service, totp_code=code)


def test_login_with_a_wrong_code_is_refused_and_recorded_as_a_failure(
    db: Session, world: World, hasher: PasswordService, sessions: SessionService,
    service: TotpService, clock: FakeClock,
) -> None:
    secret, _ = _enroll(db, world, service, clock)
    with pytest.raises(InvalidSecondFactorError):
        _login(db, world, hasher, sessions, service, totp_code=_wrong_code(secret, clock))
    attempts = db.scalars(select(TentativeConnexion)).all()
    assert [a.reussie for a in attempts] == [False]
    assert _sessions_count(db) == 0


def test_wrong_second_factor_codes_lock_the_account_like_wrong_passwords(
    db: Session, world: World, hasher: PasswordService, sessions: SessionService,
    service: TotpService, clock: FakeClock,
) -> None:
    secret, _ = _enroll(db, world, service, clock)
    clock.advance(seconds=60)
    wrong = _wrong_code(secret, clock)
    for _ in range(5):
        with pytest.raises(InvalidSecondFactorError):
            _login(db, world, hasher, sessions, service, totp_code=wrong)
    good = totp_code(secret, clock())
    with pytest.raises(TooManyAttemptsError):
        _login(db, world, hasher, sessions, service, totp_code=good)
    clock.advance(seconds=61)
    assert _login(db, world, hasher, sessions, service, totp_code=totp_code(secret, clock()))


def test_requests_without_a_code_never_reset_the_failure_counter(
    db: Session, world: World, hasher: PasswordService, sessions: SessionService,
    service: TotpService, clock: FakeClock,
) -> None:
    """Un mot de passe volé ne permet pas de deviner le code en alternant avec des demandes à vide."""
    secret, _ = _enroll(db, world, service, clock)
    clock.advance(seconds=60)
    wrong = _wrong_code(secret, clock)
    for _ in range(5):
        with pytest.raises(InvalidSecondFactorError):
            _login(db, world, hasher, sessions, service, totp_code=wrong)
        with pytest.raises((SecondFactorRequiredError, TooManyAttemptsError)):
            _login(db, world, hasher, sessions, service)
    with pytest.raises(TooManyAttemptsError):
        _login(db, world, hasher, sessions, service, totp_code=totp_code(secret, clock()))


def test_requests_without_a_code_do_not_count_as_failures(
    db: Session, world: World, hasher: PasswordService, sessions: SessionService,
    service: TotpService, clock: FakeClock,
) -> None:
    secret, _ = _enroll(db, world, service, clock)
    clock.advance(seconds=60)
    for _ in range(12):
        with pytest.raises(SecondFactorRequiredError):
            _login(db, world, hasher, sessions, service)
    assert _login(db, world, hasher, sessions, service, totp_code=totp_code(secret, clock()))


def test_login_fails_closed_when_no_totp_service_is_given(
    db: Session, world: World, hasher: PasswordService, sessions: SessionService,
    service: TotpService, clock: FakeClock,
) -> None:
    secret, _ = _enroll(db, world, service, clock)
    clock.advance(seconds=60)
    with pytest.raises(InvalidSecondFactorError):
        _login(db, world, hasher, sessions, None, totp_code=totp_code(secret, clock()))
    assert _sessions_count(db) == 0


def test_login_reports_that_enrollment_is_required_by_the_role(
    db: Session, world: World, hasher: PasswordService, sessions: SessionService,
    service: TotpService, clock: FakeClock,
) -> None:
    _role_of(db).exige_2fa = True
    db.flush()
    result = _login(db, world, hasher, sessions, service, entreprise_id=world.entreprise.id)
    assert result.must_enroll_2fa is True
    secret, _ = _enroll(db, world, service, clock)
    clock.advance(seconds=60)
    again = _login(
        db, world, hasher, sessions, service,
        entreprise_id=world.entreprise.id, totp_code=totp_code(secret, clock()),
    )
    assert again.must_enroll_2fa is False
