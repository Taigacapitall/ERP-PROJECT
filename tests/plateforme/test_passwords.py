"""Tests B3 : politique, hachage, re-hachage, mots courants, mot de passe temporaire, journaux."""

from __future__ import annotations

import logging

import pytest

from vorpal.plateforme.security.passwords import (
    Argon2Params,
    PasswordPolicyError,
    PasswordService,
    common_passwords,
)

FAST = Argon2Params(memory_kib=8, time_cost=1, parallelism=1)
GOOD = "k7!rT9#wXz2$Qm4n"


@pytest.fixture(scope="module")
def svc() -> PasswordService:
    return PasswordService(params=FAST)


def test_min_length_is_8(svc: PasswordService) -> None:
    with pytest.raises(PasswordPolicyError) as exc:
        svc.validate("k7!rT9#")
    assert exc.value.code == "password_too_short"
    assert svc.validate("k7!rT9#w") == "k7!rT9#w"


def test_max_length_128(svc: PasswordService) -> None:
    assert svc.validate("x7" * 64)
    with pytest.raises(PasswordPolicyError) as exc:
        svc.validate("x7" * 64 + "a")
    assert exc.value.code == "password_too_long"


def test_no_composition_rules(svc: PasswordService) -> None:
    assert svc.validate("zqxjkwvbnm")  # minuscules seules acceptées


def test_common_passwords_refused_case_insensitive_and_nfkc(svc: PasswordService) -> None:
    assert len(common_passwords()) > 9000
    assert common_passwords() is common_passwords()  # chargé une seule fois
    long_common = [w for w in sorted(common_passwords()) if len(w) >= 8][:5]
    for word in [*long_common, "PassWord", "\uff30\uff21\uff33\uff33\uff37\uff2f\uff32\uff24"]:
        with pytest.raises(PasswordPolicyError) as exc:
            svc.validate(word)
        assert exc.value.code == "password_common"


def test_password_equal_to_email_refused(svc: PasswordService) -> None:
    with pytest.raises(PasswordPolicyError) as exc:
        svc.validate("Ali.Baba@exemple.cd", email="ali.baba@exemple.cd")
    assert exc.value.code == "password_equals_email"


def test_blank_refused(svc: PasswordService) -> None:
    with pytest.raises(PasswordPolicyError):
        svc.validate(" " * 10)


def test_hash_verify_and_default_params() -> None:
    real = PasswordService()
    hashed = real.hash(GOOD)
    assert hashed.startswith("$argon2id$v=19$m=19456,t=2,p=1$")
    assert GOOD not in hashed
    assert real.verify(hashed, GOOD)
    assert not real.verify(hashed, GOOD + "x")
    assert not real.needs_rehash(hashed)


def test_verify_handles_garbage_and_oversize(svc: PasswordService) -> None:
    assert not svc.verify("pas-un-hash", GOOD)
    assert not svc.verify(svc.hash(GOOD), "a" * 10_000)


def test_rehash_needed_when_params_change(svc: PasswordService) -> None:
    old = svc.hash(GOOD)
    newer = PasswordService(params=Argon2Params(memory_kib=16, time_cost=1, parallelism=1))
    assert newer.needs_rehash(old)
    new_hash = newer.hash_unchecked(GOOD)
    assert newer.verify(new_hash, GOOD) and not newer.needs_rehash(new_hash)


def test_nfkc_equivalent_passwords_match(svc: PasswordService) -> None:
    hashed = svc.hash("\uff4b7!\uff52T9#\uff57Xz2")
    assert svc.verify(hashed, "k7!rT9#wXz2")


def test_temporary_password(svc: PasswordService) -> None:
    seen = {svc.generate_temporary() for _ in range(200)}
    assert len(seen) > 190
    for pw in seen:
        assert len(pw) == 8 and set(pw) <= set("ABCDEFGHJKLMNPQRSTUVWXYZ23456789")
        svc.validate(pw)


def test_strength_indicator(svc: PasswordService) -> None:
    assert svc.strength("password") == 0
    assert svc.strength("short") == 0
    assert svc.strength("zqxjkwvb") == 1
    assert svc.strength(GOOD) >= 3
    assert svc.strength(GOOD) >= svc.strength("zqxjkwvbnm")


def test_measure_reports_timings(svc: PasswordService) -> None:
    timing = svc.measure(samples=5)
    assert timing.samples == 5 and 0 < timing.mean_s and 0 < timing.p95_s


def test_no_plaintext_in_logs_repr_or_errors(
    svc: PasswordService, caplog: pytest.LogCaptureFixture
) -> None:
    secret = "Zk9#unique-secret-Qw"
    with caplog.at_level(logging.DEBUG):
        hashed = svc.hash(secret)
        svc.verify(hashed, secret)
        svc.verify(hashed, secret + "x")
        svc.dummy_verify(secret)
        with pytest.raises(PasswordPolicyError) as exc:
            svc.validate("short7")
    assert secret not in caplog.text
    assert secret not in repr(svc) and secret not in hashed
    assert "short7" not in str(exc.value) and "short7" not in repr(exc.value)
