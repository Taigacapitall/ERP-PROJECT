"""Brique C7 : domaine pur de l'abonnement (statut effectif, rappels, lien avec l'entreprise).

Aucune base, aucune horloge réelle : le « jour » est un paramètre. Les frontières (veille, jour et
lendemain de l'échéance, dernier jour de grâce) sont testées une à une.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta, timezone

import pytest

from vorpal.plateforme.tenancy.subscription import (
    IMPLICIT_STATE,
    SubscriptionState,
    effective_status,
    next_company_status,
    reference_day,
    reminder_level,
)

DUE = date(2026, 12, 10)


def state(statut: str, due: date | None = DUE, grace: int = 7) -> SubscriptionState:
    return SubscriptionState(statut=statut, echeance_le=due, delai_grace_jours=grace)


# -- 1. actif et essai : accès complet jusqu'à l'échéance INCLUSE ------------------------------------
@pytest.mark.parametrize("statut", ["actif", "essai"])
def test_full_access_up_to_and_including_the_due_date(statut: str) -> None:
    for today in (DUE - timedelta(days=30), DUE - timedelta(days=1), DUE):
        eff = effective_status(state(statut), today)
        assert (eff.statut, eff.allows_access, eff.read_only) == (statut, True, False)
        assert not eff.automatique


@pytest.mark.parametrize("statut", ["actif", "essai"])
def test_the_day_after_the_due_date_is_grace_read_only(statut: str) -> None:
    eff = effective_status(state(statut), DUE + timedelta(days=1))
    assert (eff.statut, eff.allows_access, eff.read_only) == ("grace", True, True)
    assert eff.automatique
    assert eff.grace_fin_le == DUE + timedelta(days=7)


@pytest.mark.parametrize("statut", ["actif", "essai"])
def test_last_day_of_grace_is_still_read_only_then_suspended(statut: str) -> None:
    last = DUE + timedelta(days=7)
    assert effective_status(state(statut), last).statut == "grace"
    after = effective_status(state(statut), last + timedelta(days=1))
    assert (after.statut, after.allows_access, after.read_only) == ("suspendu", False, False)


def test_zero_grace_days_suspends_the_day_after_the_due_date() -> None:
    assert effective_status(state("actif", grace=0), DUE).statut == "actif"
    assert effective_status(state("actif", grace=0), DUE + timedelta(days=1)).statut == "suspendu"


def test_no_due_date_never_cuts_automatically() -> None:
    for statut in ("actif", "essai"):
        far = effective_status(state(statut, due=None), date(2099, 1, 1))
        assert (far.statut, far.allows_access, far.read_only) == (statut, True, False)
        assert far.jours_restants is None and far.rappel is None


# -- 2. états posés à la main ------------------------------------------------------------------------
@pytest.mark.parametrize("statut", ["suspendu", "resilie"])
def test_suspended_and_terminated_are_refused_whatever_the_due_date(statut: str) -> None:
    for due in (None, DUE + timedelta(days=400), DUE - timedelta(days=400)):
        eff = effective_status(state(statut, due=due), DUE)
        assert (eff.statut, eff.allows_access, eff.read_only) == (statut, False, False)
        assert not eff.automatique


def test_manual_grace_without_due_date_stays_read_only_until_changed() -> None:
    eff = effective_status(state("grace", due=None), date(2099, 1, 1))
    assert (eff.statut, eff.allows_access, eff.read_only) == ("grace", True, True)


def test_stored_grace_with_a_due_date_ends_with_the_grace_window() -> None:
    """Une grâce matérialisée (ou posée avec une échéance dépassée) ne devient jamais permanente."""
    last = DUE + timedelta(days=7)
    assert effective_status(state("grace"), last).statut == "grace"
    over = effective_status(state("grace"), last + timedelta(days=1))
    assert (over.statut, over.allows_access, over.automatique) == ("suspendu", False, True)


def test_manual_grace_before_the_due_date_stays_grace() -> None:
    eff = effective_status(state("grace"), DUE - timedelta(days=20))
    assert (eff.statut, eff.read_only) == ("grace", True)


# -- 3. rappels (15 puis 7 jours) ----------------------------------------------------------------------
@pytest.mark.parametrize(
    ("remaining", "level"),
    [(30, None), (16, None), (15, 15), (10, 15), (8, 15), (7, 7), (3, 7), (0, 7)],
)
def test_reminder_levels(remaining: int, level: int | None) -> None:
    assert reminder_level(remaining) == level
    eff = effective_status(state("actif"), DUE - timedelta(days=remaining))
    assert (eff.jours_restants, eff.rappel) == (remaining, level)


def test_no_reminder_once_the_due_date_has_passed() -> None:
    assert reminder_level(-1) is None
    eff = effective_status(state("actif"), DUE + timedelta(days=2))
    assert eff.rappel is None and eff.jours_restants is None


def test_reminders_also_apply_to_a_trial() -> None:
    eff = effective_status(state("essai"), DUE - timedelta(days=9))
    assert eff.rappel == 15


# -- 4. entreprise sans ligne d'abonnement (décision n°3) ------------------------------------------------
def test_implicit_state_is_active_without_due_date() -> None:
    eff = effective_status(IMPLICIT_STATE, date(2099, 1, 1))
    assert (eff.statut, eff.allows_access, eff.read_only, eff.rappel) == ("actif", True, False, None)


# -- 5. lien entre abonnement et statut de l'entreprise -------------------------------------------------
@pytest.mark.parametrize(
    ("current", "subscription", "expected"),
    [
        ("active", "suspendu", "suspendue"),
        ("active", "resilie", "suspendue"),
        ("suspendue", "actif", "active"),
        ("suspendue", "essai", "active"),
        ("suspendue", "grace", "active"),
        ("active", "grace", "active"),
        ("active", "actif", "active"),
        ("suspendue", "suspendu", "suspendue"),
    ],
)
def test_company_status_follows_the_subscription(current: str, subscription: str, expected: str) -> None:
    assert next_company_status(current, subscription) == expected


@pytest.mark.parametrize("current", ["archivee", "en_attente_validation"])
@pytest.mark.parametrize("subscription", ["essai", "actif", "grace", "suspendu", "resilie"])
def test_archived_and_pending_companies_are_never_touched(current: str, subscription: str) -> None:
    assert next_company_status(current, subscription) == current


# -- 6. le « jour » est UTC (décision n°7) --------------------------------------------------------------
def test_reference_day_is_the_utc_day() -> None:
    assert reference_day(datetime(2026, 12, 10, 23, 59, tzinfo=UTC)) == DUE
    assert reference_day(datetime(2026, 12, 11, 0, 0, tzinfo=UTC)) == date(2026, 12, 11)
    # 01:30 à Lubumbashi (UTC+2) le 11 = 23:30 UTC le 10 : encore le 10.
    assert reference_day(datetime(2026, 12, 11, 1, 30, tzinfo=timezone(timedelta(hours=2)))) == DUE
    assert reference_day(datetime(2026, 12, 10, 12, 0)) == DUE  # naïf : supposé UTC
