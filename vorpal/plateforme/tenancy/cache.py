"""Cache de contextes à compteur d'usage (brique C3, cahier v1.1 §5.1 et §8.1).

Mécanique pure (bibliothèque standard seulement) derrière ``TenantRuntime`` : un cache LRU borné de
valeurs coûteuses (ici, le contexte complet d'une entreprise) dont chaque utilisateur détient un
**bail** (``Lease``). Garanties, toutes vérifiées par ``tests/plateforme/test_cache.py`` :

- **Borne** : jamais plus de ``max_entries`` valeurs vivantes, fermeture comprise (une valeur en cours
  de fermeture compte encore : ses connexions ne sont pas encore rendues). Le nombre de connexions
  est donc borné par ``max_entries x pool`` (plafond global, cahier §5.1).
- **Jamais de coupure** : une valeur utilisée (au moins un bail) n'est ni évincée ni fermée ; une
  invalidation ou un arrêt la *retire* seulement, et elle se ferme au dernier bail rendu.
- **Une seule instance par clé** : deux valeurs de la même clé ne vivent jamais en même temps (le rôle
  PostgreSQL d'une entreprise est limité à 4+2 connexions). Un remplacement attend la fermeture de
  l'ancienne valeur.
- **Construction unique** : N demandes simultanées pour la même clé ne construisent qu'une valeur ;
  les autres attendent. Une construction qui échoue ne laisse rien derrière elle et l'erreur est
  rendue aux demandes en attente (pas de tempête de reconstructions).
- **Fermeture systématique** : ``close`` est appelé une fois et une seule pour chaque valeur
  construite, même si la fermeture lève une exception (la clé est libérée quand même).
- **Aucune fuite** : un bail jamais rendu est rendu à sa destruction (avec un avertissement).

Aucun verrou n'est tenu pendant ``build``, ``close`` ou ``validate`` (opérations lentes) : seules les
écritures sur la table des entrées sont sérialisées.
"""

from __future__ import annotations

import contextlib
import copy
import logging
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import Enum
from types import TracebackType
from typing import Generic, TypeVar

from vorpal.core.errors import VorpalError

V = TypeVar("V")
Clock = Callable[[], datetime]


class CacheError(VorpalError):
    """Erreur du cache de contextes."""


class CacheClosedError(CacheError):
    """Le cache est arrêté : plus aucune demande n'est acceptée."""


class CacheSaturatedError(CacheError):
    """Toutes les places sont utilisées et aucune ne se libère dans le délai imparti."""


class LeaseReleasedError(CacheError):
    """Le bail a déjà été rendu : la valeur ne doit plus être utilisée."""


class _State(Enum):
    LOADING = "loading"  # construction en cours (hors verrou)
    READY = "ready"  # utilisable, évinçable quand elle n'a plus de bail
    RETIRING = "retiring"  # utilisée mais retirée : se ferme au dernier bail rendu
    CLOSING = "closing"  # fermeture en cours (la clé reste occupée jusqu'à la fin)
    FAILED = "failed"  # construction échouée (déjà retirée de la table)


class _Slot(Generic[V]):
    __slots__ = ("error", "key", "last_used", "stale", "state", "users", "validated_at", "value")

    def __init__(self, key: str, now: datetime) -> None:
        self.key = key
        self.state = _State.LOADING
        self.value: V | None = None
        self.users = 0
        self.last_used = now
        self.validated_at = now
        self.stale = False  # invalidée pendant sa construction
        self.error: Exception | None = None


@dataclass(frozen=True)
class CacheStats:
    live: int  # valeurs construites et pas encore fermées
    in_use: int  # valeurs ayant au moins un bail
    loading: int  # constructions en cours
    opened: int  # valeurs construites depuis le début
    closed: int  # valeurs fermées depuis le début


def _utc_now() -> datetime:
    return datetime.now(UTC)


class Lease(Generic[V]):
    """Droit d'utiliser une valeur du cache. À rendre (``release`` ou ``with``) : une valeur utilisée
    n'est jamais fermée."""

    def __init__(self, cache: LeasedCache[V], slot: _Slot[V], value: V) -> None:
        self._cache = cache
        self._slot = slot
        self._value = value
        self._released = False

    @property
    def key(self) -> str:
        return self._slot.key

    @property
    def value(self) -> V:
        if self._released:
            raise LeaseReleasedError("Bail déjà rendu.", code="lease_released")
        return self._value

    @property
    def released(self) -> bool:
        return self._released

    def release(self) -> None:
        """Rend le bail (idempotent)."""
        self._cache._release_lease(self)

    def __enter__(self) -> V:
        return self.value

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.release()

    def __del__(self) -> None:  # filet de sécurité : jamais de valeur bloquée par un bail oublié
        with contextlib.suppress(Exception):  # arrêt de l'interpréteur : rien d'utile à faire
            if not self._released:
                logging.getLogger("vorpal.plateforme.tenancy").warning(
                    "Bail %r non rendu : libéré à sa destruction.", self._slot.key
                )
                self.release()


class LeasedCache(Generic[V]):
    def __init__(
        self,
        *,
        build: Callable[[str], V],
        close: Callable[[V], None],
        max_entries: int,
        idle_ttl: timedelta | None = None,
        acquire_timeout: float = 30.0,
        validate: Callable[[str, V], None] | None = None,
        validate_every: timedelta = timedelta(0),
        clock: Clock = _utc_now,
        logger: logging.Logger | None = None,
    ) -> None:
        if max_entries < 1:
            raise CacheError("Le cache doit pouvoir contenir au moins une entrée.", code="invalid")
        if acquire_timeout < 0:
            raise CacheError("Le délai d'attente ne peut pas être négatif.", code="invalid")
        self._build = build
        self._close = close
        self._max = max_entries
        self._idle_ttl = idle_ttl
        self._timeout = acquire_timeout
        self._validate = validate
        self._validate_every = validate_every
        self._clock = clock
        self._log = logger or logging.getLogger("vorpal.plateforme.tenancy")
        self._cond = threading.Condition()
        self._slots: OrderedDict[str, _Slot[V]] = OrderedDict()
        self._closed = False
        self._opened = 0
        self._closed_count = 0

    # -- API publique ---------------------------------------------------------------------------
    def acquire(self, key: str) -> Lease[V]:
        deadline = time.monotonic() + self._timeout
        while True:
            to_close: list[_Slot[V]] = []
            ready: tuple[_Slot[V], V] | None = None
            build: _Slot[V] | None = None
            error: Exception | None = None
            with self._cond:
                if self._closed:
                    raise CacheClosedError("Le contexte d'exécution est arrêté.", code="runtime_closed")
                now = self._clock()
                to_close.extend(self._expire_idle_locked(now))
                slot = self._slots.get(key)
                if slot is not None and slot.state is _State.READY:
                    value = slot.value
                    assert value is not None  # READY implique une valeur construite
                    slot.users += 1
                    slot.last_used = now
                    self._slots.move_to_end(key)
                    ready = (slot, value)
                elif slot is not None:
                    # LOADING : attendre le résultat ; RETIRING/CLOSING : la clé doit d'abord se libérer.
                    if not self._wait_locked(deadline):
                        error = self._saturated(key)
                    elif slot.error is not None:  # sa construction a échoué : même résultat pour tous
                        error = self._clone(slot.error)
                elif len(self._slots) >= self._max:
                    victim = self._pick_victim_locked()
                    if victim is not None:
                        victim.state = _State.CLOSING
                        to_close.append(victim)
                    elif not self._wait_locked(deadline):
                        error = self._saturated(key)
                else:
                    build = _Slot(key=key, now=now)
                    self._slots[key] = build
            for closing in to_close:
                self._finish_close(closing)
            if error is not None:
                raise error
            if ready is not None:
                return self._validated(*ready)
            if build is not None:
                return self._construct(build)

    def invalidate(self, key: str) -> None:
        """Retire la valeur : fermée tout de suite si libre, sinon au dernier bail rendu."""
        closing: _Slot[V] | None = None
        with self._cond:
            slot = self._slots.get(key)
            if slot is None:
                return
            if slot.state is _State.LOADING:
                slot.stale = True
            elif slot.state is _State.READY:
                if slot.users == 0:
                    slot.state = _State.CLOSING
                    closing = slot
                else:
                    slot.state = _State.RETIRING
        if closing is not None:
            self._finish_close(closing)

    def reap(self) -> int:
        """Ferme les valeurs libres inactives depuis plus de ``idle_ttl`` ; renvoie leur nombre."""
        with self._cond:
            expired = self._expire_idle_locked(self._clock())
        for slot in expired:
            self._finish_close(slot)
        return len(expired)

    def close(self, wait: float = 0.0) -> None:
        """Arrêt propre : plus de nouvelle demande, valeurs libres fermées, valeurs utilisées fermées au
        dernier bail rendu. Après ``wait`` secondes, ce qui reste est fermé de force (journalisé)."""
        to_close: list[_Slot[V]] = []
        with self._cond:
            self._closed = True
            for slot in self._slots.values():
                if slot.state is _State.READY:
                    if slot.users == 0:
                        slot.state = _State.CLOSING
                        to_close.append(slot)
                    else:
                        slot.state = _State.RETIRING
            self._cond.notify_all()
        for slot in to_close:
            self._finish_close(slot)
        deadline = time.monotonic() + max(wait, 0.0)
        forced: list[_Slot[V]] = []
        with self._cond:
            while self._slots and time.monotonic() < deadline:
                self._cond.wait(max(deadline - time.monotonic(), 0.0))
            for slot in self._slots.values():
                if slot.state is _State.RETIRING:
                    slot.state = _State.CLOSING
                    forced.append(slot)
        for slot in forced:
            self._log.warning(
                "Arrêt : %r fermé de force (%d bail(s) non rendu(s)).", slot.key, slot.users
            )
            self._finish_close(slot)

    def stats(self) -> CacheStats:
        with self._cond:
            return CacheStats(
                live=self._opened - self._closed_count,
                in_use=sum(1 for s in self._slots.values() if s.users > 0),
                loading=sum(1 for s in self._slots.values() if s.state is _State.LOADING),
                opened=self._opened,
                closed=self._closed_count,
            )

    def keys(self) -> list[str]:
        """Clés présentes, de la moins récemment utilisée à la plus récente (toutes situations)."""
        with self._cond:
            return list(self._slots)

    # -- verrou tenu (suffixe _locked) ------------------------------------------------------------
    def _expire_idle_locked(self, now: datetime) -> list[_Slot[V]]:
        if self._idle_ttl is None:
            return []
        expired = [
            s
            for s in self._slots.values()
            if s.state is _State.READY and s.users == 0 and now - s.last_used >= self._idle_ttl
        ]
        for slot in expired:
            slot.state = _State.CLOSING
        return expired

    def _pick_victim_locked(self) -> _Slot[V] | None:
        for slot in self._slots.values():  # ordre LRU : la moins récente d'abord
            if slot.state is _State.READY and slot.users == 0:
                return slot
        return None

    def _wait_locked(self, deadline: float) -> bool:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return False
        self._cond.wait(remaining)
        return True

    # -- hors verrou ------------------------------------------------------------------------------
    @staticmethod
    def _saturated(key: str) -> CacheSaturatedError:
        return CacheSaturatedError(
            f"Aucune place disponible pour {key!r} dans le délai imparti.", code="runtime_saturated"
        )

    @staticmethod
    def _clone(error: Exception) -> Exception:
        """Copie de l'erreur de construction pour une demande en attente (pas d'objet partagé)."""
        try:
            return copy.copy(error).with_traceback(None)
        except Exception:
            return CacheError(f"Construction impossible : {error}", code="build_failed")

    def _construct(self, slot: _Slot[V]) -> Lease[V]:
        try:
            value = self._build(slot.key)
        except BaseException as exc:
            with self._cond:
                slot.error = exc if isinstance(exc, Exception) else None
                slot.state = _State.FAILED
                if self._slots.get(slot.key) is slot:
                    del self._slots[slot.key]
                self._cond.notify_all()
            raise
        reject = False
        with self._cond:
            slot.value = value
            self._opened += 1
            if self._closed:
                slot.state = _State.CLOSING
                reject = True
            else:
                slot.users = 1
                slot.last_used = slot.validated_at = self._clock()
                slot.state = _State.RETIRING if slot.stale else _State.READY
                self._slots.move_to_end(slot.key)
            self._cond.notify_all()
        if reject:
            self._finish_close(slot)
            raise CacheClosedError("Le contexte d'exécution est arrêté.", code="runtime_closed")
        return Lease(self, slot, value)

    def _validated(self, slot: _Slot[V], value: V) -> Lease[V]:
        lease = Lease(self, slot, value)
        if self._validate is None:
            return lease
        now = self._clock()
        with self._cond:
            due = now - slot.validated_at >= self._validate_every
        if not due:
            return lease
        try:
            self._validate(slot.key, value)
        except BaseException:
            self.invalidate(slot.key)  # avant de rendre : la valeur n'est plus servie
            lease.release()
            raise
        with self._cond:
            slot.validated_at = now
        return lease

    def _release_lease(self, lease: Lease[V]) -> None:
        """Rend un bail (idempotent) ; ferme la valeur si elle était retirée et n'a plus de bail."""
        slot = lease._slot
        closing = False
        with self._cond:
            if lease._released:
                return
            lease._released = True
            slot.users -= 1
            slot.last_used = self._clock()
            if slot.users == 0 and slot.state is _State.RETIRING:
                slot.state = _State.CLOSING
                closing = True
            self._cond.notify_all()
        if closing:
            self._finish_close(slot)

    def _finish_close(self, slot: _Slot[V]) -> None:
        """Ferme la valeur (une seule fois), puis libère la clé, même si la fermeture échoue."""
        value, slot.value = slot.value, None
        try:
            if value is not None:
                self._close(value)
        except Exception:
            self._log.exception("Échec de la fermeture de %r (clé libérée malgré tout).", slot.key)
        finally:
            with self._cond:
                if value is not None:
                    self._closed_count += 1
                if self._slots.get(slot.key) is slot:
                    del self._slots[slot.key]
                self._cond.notify_all()
