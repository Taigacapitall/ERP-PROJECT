"""Tests de vorpal.plateforme.tenancy.cache (brique C3) : cache LRU à compteur d'usage.

Aucune base de données : le cache est testé sur des valeurs factices dont on suit la construction et la
fermeture. Ce fichier est volontairement indépendant de ``conftest.py`` (horloge locale).
"""

from __future__ import annotations

import gc
import logging
import random
import threading
import time
from datetime import UTC, datetime, timedelta

import pytest

from vorpal.core.errors import ValidationError
from vorpal.plateforme.tenancy.cache import (
    CacheClosedError,
    CacheError,
    CacheSaturatedError,
    Lease,
    LeasedCache,
    LeaseReleasedError,
)

WAIT = 10.0  # délai de sécurité des attentes de test (jamais atteint si le code est correct)


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 11, 30, 8, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **kwargs: float) -> None:
        self.now += timedelta(**kwargs)


class Value:
    def __init__(self, key: str, number: int) -> None:
        self.key = key
        self.number = number

    def __repr__(self) -> str:
        return f"Value({self.key!r}, {self.number})"


class Probe:
    """Construit et ferme des valeurs en vérifiant les invariants du cache."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.built: list[Value] = []
        self.closed: list[Value] = []
        self.live: set[Value] = set()
        self.max_live = 0
        self.duplicate_key = False  # deux valeurs vivantes pour la même clé
        self.events: list[str] = []
        self.fail_build: dict[str, Exception] = {}
        self.fail_close: set[str] = set()
        self.build_gate: threading.Event | None = None
        self.build_started = threading.Event()
        self.build_delay = 0.0
        self.close_delay = 0.0

    def build(self, key: str) -> Value:
        self.build_started.set()
        if self.build_gate is not None:
            assert self.build_gate.wait(WAIT)
        if self.build_delay:
            time.sleep(self.build_delay)
        with self.lock:
            error = self.fail_build.pop(key, None)
            if error is not None:
                self.events.append(f"build-failed:{key}")
                raise error
            if any(v.key == key for v in self.live):
                self.duplicate_key = True
            value = Value(key, len(self.built) + 1)
            self.built.append(value)
            self.live.add(value)
            self.max_live = max(self.max_live, len(self.live))
            self.events.append(f"build:{key}")
            return value

    def close(self, value: Value) -> None:
        if self.close_delay:
            time.sleep(self.close_delay)  # pendant ce temps la valeur est « en cours de fermeture »
        with self.lock:
            self.live.discard(value)
            self.closed.append(value)
            self.events.append(f"close:{value.key}")
            if value.key in self.fail_close:
                raise RuntimeError("fermeture en échec")

    def closed_keys(self) -> list[str]:
        return [v.key for v in self.closed]


def make(
    probe: Probe,
    max_entries: int = 2,
    clock: Clock | None = None,
    **kwargs: object,
) -> LeasedCache[Value]:
    kwargs.setdefault("acquire_timeout", WAIT)
    return LeasedCache(
        build=probe.build,
        close=probe.close,
        max_entries=max_entries,
        clock=clock or Clock(),
        **kwargs,  # type: ignore[arg-type]
    )


def run_threads(targets: list[object]) -> list[BaseException]:
    """Lance chaque cible dans un fil, attend la fin et renvoie les exceptions levées."""
    errors: list[BaseException] = []

    def wrap(target: object) -> None:
        try:
            target()  # type: ignore[operator]
        except BaseException as exc:
            errors.append(exc)

    threads = [threading.Thread(target=wrap, args=(t,)) for t in targets]
    for t in threads:
        t.start()
    for t in threads:
        t.join(WAIT * 3)
        assert not t.is_alive(), "fil bloqué : interblocage ou attente infinie"
    return errors


# -- bases : construction, réutilisation, baux -----------------------------------------------------
def test_builds_once_and_reuses() -> None:
    probe = Probe()
    cache = make(probe)
    first = cache.acquire("a")
    second = cache.acquire("a")
    assert first.value is second.value
    assert [v.key for v in probe.built] == ["a"]
    assert cache.stats().in_use == 1 and cache.stats().live == 1
    first.release()
    second.release()
    assert cache.stats().in_use == 0
    assert probe.closed == []  # libre mais pas évincée : elle reste en cache


def test_lease_is_a_context_manager_and_release_is_idempotent() -> None:
    probe = Probe()
    cache = make(probe)
    with cache.acquire("a") as value:
        assert value.key == "a"
        assert cache.stats().in_use == 1
    assert cache.stats().in_use == 0
    lease = cache.acquire("a")
    lease.release()
    lease.release()  # sans effet : le compteur ne devient jamais négatif
    other = cache.acquire("a")
    assert cache.stats().in_use == 1
    other.release()
    with pytest.raises(LeaseReleasedError):
        _ = lease.value
    assert lease.released is True


def test_invalid_parameters() -> None:
    probe = Probe()
    with pytest.raises(CacheError):
        make(probe, max_entries=0)
    with pytest.raises(CacheError):
        make(probe, acquire_timeout=-1)


# -- éviction : LRU, jamais une valeur utilisée ------------------------------------------------------
def test_lru_eviction_order() -> None:
    probe = Probe()
    cache = make(probe, max_entries=2)
    cache.acquire("a").release()
    cache.acquire("b").release()
    cache.acquire("a").release()  # « a » redevient la plus récente
    cache.acquire("c").release()  # évince « b », la moins récemment utilisée
    assert probe.closed_keys() == ["b"]
    assert cache.keys() == ["a", "c"]
    assert cache.stats().live == 2


def test_in_use_value_is_never_evicted() -> None:
    probe = Probe()
    cache = make(probe, max_entries=2, acquire_timeout=0.3)
    held_a = cache.acquire("a")
    held_b = cache.acquire("b")
    with pytest.raises(CacheSaturatedError) as caught:
        cache.acquire("c")
    assert caught.value.code == "runtime_saturated"
    assert probe.closed == []  # rien n'a été coupé
    assert held_a.value is probe.built[0] and held_b.value is probe.built[1]
    held_a.release()
    cache.acquire("c").release()  # une place s'est libérée : « a » (libre) est évincée
    assert probe.closed_keys() == ["a"]
    held_b.release()


def test_blocked_acquire_proceeds_when_a_lease_is_released() -> None:
    probe = Probe()
    cache = make(probe, max_entries=1)
    held = cache.acquire("a")
    got: list[str] = []

    def second() -> None:
        with cache.acquire("b") as value:
            got.append(value.key)

    thread = threading.Thread(target=second)
    thread.start()
    time.sleep(0.2)
    assert got == []  # bloquée : la seule place est utilisée
    held.release()
    thread.join(WAIT)
    assert got == ["b"] and probe.closed_keys() == ["a"]


def test_capacity_counts_values_being_closed() -> None:
    probe = Probe()
    probe.close_delay = 0.2
    cache = make(probe, max_entries=1)
    cache.acquire("a").release()
    cache.acquire("b").release()  # « a » se ferme (0,2 s) AVANT que « b » ne soit construite
    assert probe.events == ["build:a", "close:a", "build:b"]
    assert probe.max_live == 1


# -- inactivité --------------------------------------------------------------------------------------
def test_idle_values_expire_but_in_use_ones_do_not() -> None:
    probe = Probe()
    clock = Clock()
    cache = make(probe, max_entries=5, clock=clock, idle_ttl=timedelta(minutes=10))
    cache.acquire("a").release()
    held = cache.acquire("b")
    clock.advance(minutes=9)
    assert cache.reap() == 0
    clock.advance(minutes=2)  # « a » est libre depuis 11 min ; « b » est utilisée depuis 11 min
    assert cache.reap() == 1
    assert probe.closed_keys() == ["a"]
    assert cache.keys() == ["b"]
    held.release()
    clock.advance(minutes=9)
    assert cache.reap() == 0  # l'inactivité se compte depuis le DERNIER usage (libération)
    clock.advance(minutes=2)
    assert cache.reap() == 1 and probe.closed_keys() == ["a", "b"]


def test_expiry_happens_opportunistically_on_acquire() -> None:
    probe = Probe()
    clock = Clock()
    cache = make(probe, max_entries=5, clock=clock, idle_ttl=timedelta(minutes=10))
    cache.acquire("a").release()
    clock.advance(minutes=11)
    cache.acquire("b").release()
    assert probe.closed_keys() == ["a"]


def test_use_refreshes_idle_timer() -> None:
    probe = Probe()
    clock = Clock()
    cache = make(probe, max_entries=5, clock=clock, idle_ttl=timedelta(minutes=10))
    cache.acquire("a").release()
    clock.advance(minutes=8)
    cache.acquire("a").release()
    clock.advance(minutes=8)
    assert cache.reap() == 0


# -- construction unique, échec ---------------------------------------------------------------------
def test_concurrent_requests_build_a_single_value() -> None:
    probe = Probe()
    probe.build_delay = 0.2
    cache = make(probe, max_entries=3)
    seen: list[Value] = []

    def worker() -> None:
        with cache.acquire("a") as value:
            seen.append(value)

    errors = run_threads([worker] * 16)
    assert errors == []
    assert len(probe.built) == 1 and len({id(v) for v in seen}) == 1 and len(seen) == 16
    assert cache.stats().in_use == 0


def test_build_failure_leaves_nothing_behind_and_waiters_get_the_error() -> None:
    probe = Probe()
    probe.build_gate = threading.Event()
    probe.fail_build["a"] = ValidationError("base injoignable", code="tenant_unreachable")
    cache = make(probe, max_entries=3)
    errors: list[BaseException] = []
    started = threading.Event()

    def worker() -> None:
        started.set()
        try:
            cache.acquire("a")
        except BaseException as exc:
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(5)]
    for t in threads:
        t.start()
    assert started.wait(WAIT)
    assert probe.build_started.wait(WAIT)
    time.sleep(0.3)  # les autres demandes attendent la construction en cours
    probe.build_gate.set()
    for t in threads:
        t.join(WAIT)
        assert not t.is_alive()
    assert len(errors) == 5  # une seule tentative de construction, même résultat pour tous
    assert all(isinstance(e, ValidationError) and e.code == "tenant_unreachable" for e in errors)
    assert len({id(e) for e in errors}) == 5  # copies : aucun objet d'erreur partagé entre fils
    assert probe.events == ["build-failed:a"]
    assert cache.keys() == [] and cache.stats().live == 0 and cache.stats().loading == 0
    probe.build_gate = None
    with cache.acquire("a") as value:  # la clé n'est pas empoisonnée
        assert value.key == "a"


def test_unexpected_build_error_is_released_and_reraised() -> None:
    probe = Probe()
    probe.fail_build["a"] = KeyboardInterrupt()
    cache = make(probe)
    with pytest.raises(KeyboardInterrupt):
        cache.acquire("a")
    assert cache.keys() == []
    cache.acquire("a").release()


# -- invalidation ------------------------------------------------------------------------------------
def test_invalidate_idle_value_closes_it_now() -> None:
    probe = Probe()
    cache = make(probe)
    cache.acquire("a").release()
    cache.invalidate("a")
    assert probe.closed_keys() == ["a"] and cache.keys() == []
    cache.invalidate("absente")  # sans effet
    cache.acquire("a").release()
    assert [v.number for v in probe.built] == [1, 2]  # reconstruite


def test_invalidate_in_use_value_waits_for_the_last_lease() -> None:
    probe = Probe()
    cache = make(probe)
    first = cache.acquire("a")
    second = cache.acquire("a")
    cache.invalidate("a")
    assert probe.closed == []  # requêtes en cours : jamais coupées
    first.release()
    assert probe.closed == []
    second.release()
    assert probe.closed_keys() == ["a"]


def test_replacement_never_overlaps_the_retired_value() -> None:
    """Le rôle PostgreSQL est limité à 4+2 connexions : deux valeurs vivantes pour une même clé sont
    interdites. La nouvelle valeur n'est construite qu'après la fermeture de l'ancienne."""
    probe = Probe()
    cache = make(probe, max_entries=3)
    old = cache.acquire("a")
    cache.invalidate("a")
    got: list[Value] = []

    def newcomer() -> None:
        with cache.acquire("a") as value:
            got.append(value)

    thread = threading.Thread(target=newcomer)
    thread.start()
    time.sleep(0.3)
    assert got == []  # attend
    old.release()
    thread.join(WAIT)
    assert len(got) == 1 and got[0].number == 2
    assert probe.events == ["build:a", "close:a", "build:a"]
    assert probe.duplicate_key is False


def test_invalidate_during_construction() -> None:
    probe = Probe()
    probe.build_gate = threading.Event()
    cache = make(probe)
    leases: list[Lease[Value]] = []
    thread = threading.Thread(target=lambda: leases.append(cache.acquire("a")))
    thread.start()
    assert probe.build_started.wait(WAIT)
    cache.invalidate("a")
    probe.build_gate.set()
    thread.join(WAIT)
    assert leases[0].value.key == "a"  # le demandeur peut utiliser la valeur qu'il a construite
    assert probe.closed == []
    leases[0].release()
    assert probe.closed_keys() == ["a"]  # mais elle n'est pas gardée en cache


# -- validation périodique ---------------------------------------------------------------------------
def test_validation_runs_at_most_once_per_interval_and_blocks_a_refused_value() -> None:
    probe = Probe()
    clock = Clock()
    calls: list[str] = []
    state = {"refused": False}

    def validate(key: str, value: Value) -> None:
        calls.append(key)
        if state["refused"]:
            raise ValidationError("entreprise suspendue", code="company_suspended")

    cache = make(
        probe, clock=clock, validate=validate, validate_every=timedelta(seconds=30)
    )
    cache.acquire("a").release()  # construction : validée par le constructeur lui-même
    cache.acquire("a").release()
    assert calls == []  # intervalle non écoulé
    clock.advance(seconds=31)
    cache.acquire("a").release()
    assert calls == ["a"]
    cache.acquire("a").release()
    assert calls == ["a"]  # de nouveau dans l'intervalle
    state["refused"] = True
    clock.advance(seconds=31)
    with pytest.raises(ValidationError) as caught:
        cache.acquire("a")
    assert caught.value.code == "company_suspended"
    assert probe.closed_keys() == ["a"]  # la valeur refusée est fermée (plus de bail)
    assert cache.stats().in_use == 0 and cache.keys() == []


# -- arrêt -------------------------------------------------------------------------------------------
def test_close_waits_for_leases_then_refuses_new_requests() -> None:
    probe = Probe()
    cache = make(probe, max_entries=3)
    cache.acquire("libre").release()
    held = cache.acquire("utilisee")
    done = threading.Event()

    def stopper() -> None:
        cache.close(wait=WAIT)
        done.set()

    thread = threading.Thread(target=stopper)
    thread.start()
    time.sleep(0.3)
    assert not done.is_set()  # attend la requête en cours
    assert probe.closed_keys() == ["libre"]
    with pytest.raises(CacheClosedError) as caught:
        cache.acquire("autre")
    assert caught.value.code == "runtime_closed"
    held.release()
    thread.join(WAIT)
    assert done.is_set()
    assert sorted(probe.closed_keys()) == ["libre", "utilisee"]
    assert cache.stats().live == 0 and cache.keys() == []
    cache.close()  # idempotent
    assert len(probe.closed) == 2


def test_close_forces_after_the_grace_period_and_logs(caplog: pytest.LogCaptureFixture) -> None:
    probe = Probe()
    cache = make(probe)
    held = cache.acquire("a")
    with caplog.at_level(logging.WARNING, logger="vorpal.plateforme.tenancy"):
        cache.close(wait=0.1)
    assert probe.closed_keys() == ["a"]
    assert "fermé de force" in caplog.text
    held.release()  # rendre un bail après un arrêt forcé reste sans danger
    assert cache.stats().live == 0 and len(probe.closed) == 1


def test_build_finishing_after_close_is_closed_and_refused() -> None:
    probe = Probe()
    probe.build_gate = threading.Event()
    cache = make(probe)
    errors: list[BaseException] = []

    def worker() -> None:
        try:
            cache.acquire("a")
        except BaseException as exc:
            errors.append(exc)

    thread = threading.Thread(target=worker)
    thread.start()
    assert probe.build_started.wait(WAIT)
    closer = threading.Thread(target=lambda: cache.close(wait=WAIT))
    closer.start()
    time.sleep(0.2)
    probe.build_gate.set()
    thread.join(WAIT)
    closer.join(WAIT)
    assert len(errors) == 1 and isinstance(errors[0], CacheClosedError)
    assert probe.closed_keys() == ["a"] and cache.stats().live == 0  # aucune fuite


def test_close_failure_still_releases_the_key(caplog: pytest.LogCaptureFixture) -> None:
    probe = Probe()
    probe.fail_close.add("a")
    cache = make(probe, max_entries=1)
    cache.acquire("a").release()
    with caplog.at_level(logging.ERROR, logger="vorpal.plateforme.tenancy"):
        cache.acquire("b").release()  # évince « a » : sa fermeture échoue, la place est libérée quand même
    assert "Échec de la fermeture" in caplog.text
    assert probe.closed_keys() == ["a"] and cache.keys() == ["b"]
    assert cache.stats().live == 1


# -- aucune fuite ------------------------------------------------------------------------------------
def test_forgotten_lease_is_released_on_destruction(caplog: pytest.LogCaptureFixture) -> None:
    probe = Probe()
    cache = make(probe, max_entries=1, acquire_timeout=1.0)

    def forget() -> None:
        cache.acquire("a")  # le bail est détruit aussitôt, sans release()

    with caplog.at_level(logging.WARNING, logger="vorpal.plateforme.tenancy"):
        forget()
        gc.collect()
    assert "non rendu" in caplog.text
    assert cache.stats().in_use == 0
    cache.acquire("b").release()  # n'est pas bloquée : « a » était libérée donc évinçable
    assert probe.closed_keys() == ["a"]


def test_many_keys_many_threads_stay_bounded() -> None:
    """100 clés, 8 fils, 5 places : jamais plus de 5 valeurs vivantes (fermetures comprises), jamais
    deux valeurs pour la même clé, et tout est fermé à l'arrêt."""
    probe = Probe()
    probe.close_delay = 0.001
    cache = make(probe, max_entries=5)
    rng = random.Random(7)
    plan = [[f"k{rng.randrange(100)}" for _ in range(60)] for _ in range(8)]

    def worker(keys: list[str]) -> None:
        for key in keys:
            with cache.acquire(key) as value:
                assert value.key == key
                time.sleep(0.0005)

    errors = run_threads([lambda keys=keys: worker(keys) for keys in plan])
    assert errors == []
    assert probe.max_live <= 5
    assert probe.duplicate_key is False
    assert cache.stats().in_use == 0
    cache.close()
    stats = cache.stats()
    assert stats.live == 0 and stats.opened == stats.closed == len(probe.built) == len(probe.closed)
    assert probe.live == set()


def test_hundred_sequential_keys_with_five_places() -> None:
    probe = Probe()
    cache = make(probe, max_entries=5)
    for i in range(100):
        with cache.acquire(f"entreprise{i}"):
            assert cache.stats().live <= 5
    assert probe.max_live <= 5
    assert len(probe.built) == 100 and len(probe.closed) == 95
    cache.close()
    assert len(probe.closed) == 100 and probe.live == set()
