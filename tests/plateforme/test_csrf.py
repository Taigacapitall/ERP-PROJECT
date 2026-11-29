"""Tests B4 : CSRF (absent, faux, valide, lié à la session)."""

from __future__ import annotations

from vorpal.plateforme.security.csrf import csrf_token_for, requires_csrf, verify_csrf


def test_csrf_valid_missing_and_forged() -> None:
    session_token = "s" * 43
    good = csrf_token_for(session_token)
    assert verify_csrf(session_token, good)
    assert not verify_csrf(session_token, None)
    assert not verify_csrf(session_token, "")
    assert not verify_csrf(session_token, "faux")
    assert not verify_csrf(session_token, good[:-1] + ("0" if good[-1] != "0" else "1"))
    assert not verify_csrf(session_token, "é" * 64)  # non ASCII : refusé sans exception
    assert not verify_csrf(None, good)


def test_csrf_is_bound_to_the_session() -> None:
    assert csrf_token_for("a" * 43) != csrf_token_for("b" * 43)
    assert not verify_csrf("b" * 43, csrf_token_for("a" * 43))


def test_safe_methods_do_not_require_csrf() -> None:
    assert not requires_csrf("get") and not requires_csrf("OPTIONS")
    assert requires_csrf("POST") and requires_csrf("delete")
