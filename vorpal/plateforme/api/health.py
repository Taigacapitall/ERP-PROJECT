"""Sondes de santé (brique D1) : ``/healthz`` (vivacité) et ``/readyz`` (prêt à servir).

Ces routes sont à la RACINE (pas sous ``/api/v1``) : ce sont des routes d'exploitation, appelées par
l'orchestrateur, le répartiteur de charge ou la supervision, sans authentification ni entreprise.

- ``/healthz`` : le processus répond. Ne dépend de rien (une base en panne ne doit pas faire
  redémarrer l'API en boucle).
- ``/readyz`` : les dépendances déclarées répondent. Chaque vérification est exécutée hors de la
  boucle d'événements, avec un délai maximal ; une base qui ne répond plus ne bloque jamais la sonde.
  Une vérification déjà en cours (bloquée) n'est pas relancée : le verrou est tenu par le fil qui
  l'exécute, pas par l'appelant (annulé au délai, il laisserait le fil tourner), de sorte qu'une base
  muette ne peut pas faire s'empiler des fils à chaque sonde. La
  réponse donne l'état de chaque vérification (``ok``, ``failed``, ``timeout``) et JAMAIS le texte
  de l'erreur (il va au journal). Pendant l'arrêt, la sonde passe à 503 pour que le trafic soit
  détourné avant la fermeture.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, Literal

import anyio
import anyio.to_thread
from alembic.script import ScriptDirectory
from fastapi import APIRouter, Request
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.engine import Engine

from vorpal.plateforme.api.errors import Problem, ReadinessProblem, problem_response
from vorpal.plateforme.control import migrate

_log = logging.getLogger("vorpal.plateforme.api")

CHECK_OK = "ok"
CHECK_FAILED = "failed"
CHECK_TIMEOUT = "timeout"


class Health(BaseModel):
    status: Literal["ok"]


class Readiness(BaseModel):
    status: Literal["ready"]
    checks: dict[str, str]


@dataclass(frozen=True)
class ReadinessCheck:
    """Une dépendance à vérifier : ``run`` lève une exception si elle est indisponible."""

    name: str
    run: Callable[[], None]


def head_revision() -> str:
    """Dernière révision Alembic de la base de contrôle (celle que le code attend)."""
    from alembic.config import Config

    cfg = Config()
    cfg.set_main_option("script_location", str(migrate.MIGRATIONS_DIR))
    head = ScriptDirectory.from_config(cfg).get_current_head()
    if head is None:
        raise RuntimeError("Aucune migration de la base de contrôle.")
    return head


def control_database_check(engine: Engine, *, name: str = "control_database") -> ReadinessCheck:
    """La base de contrôle répond ET son schéma est à la dernière révision.

    Une API démarrée avant ``migrate.upgrade`` (ou sur une base en retard) n'est pas prête : elle
    échouerait à la première requête.
    """
    expected = head_revision()

    def run() -> None:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        current = migrate.current_revision(engine)
        if current != expected:
            raise RuntimeError(f"Base de contrôle en révision {current!r}, attendue {expected!r}.")

    return ReadinessCheck(name, run)


class ReadinessProbe:
    def __init__(self, checks: Sequence[ReadinessCheck], timeout: float) -> None:
        names = [c.name for c in checks]
        if len(set(names)) != len(names):
            raise ValueError("Les noms des vérifications de /readyz doivent être uniques.")
        self._checks = tuple(checks)
        self._timeout = timeout
        self._running = {c.name: threading.Lock() for c in checks}

    async def run(self) -> dict[str, str]:
        results: dict[str, str] = {}

        async def one(check: ReadinessCheck) -> None:
            results[check.name] = await self._run_one(check)

        async with anyio.create_task_group() as group:
            for check in self._checks:
                group.start_soon(one, check)
        return {c.name: results[c.name] for c in self._checks}  # ordre déclaré, stable

    async def _run_one(self, check: ReadinessCheck) -> str:
        running = self._running[check.name]

        def guarded() -> bool:
            # Exécuté dans le fil de travail : le verrou n'est rendu que quand la vérification se
            # termine réellement, même si l'appelant a abandonné au délai.
            if not running.acquire(blocking=False):
                return False  # l'exécution précédente est toujours bloquée
            try:
                check.run()
            finally:
                running.release()
            return True

        status = CHECK_TIMEOUT
        with anyio.move_on_after(self._timeout):
            try:
                if await anyio.to_thread.run_sync(guarded, abandon_on_cancel=True):
                    status = CHECK_OK
            except Exception:
                _log.warning("Vérification /readyz « %s » en échec.", check.name, exc_info=True)
                status = CHECK_FAILED
        if status == CHECK_TIMEOUT:
            _log.warning("Vérification /readyz « %s » : délai dépassé.", check.name)
        return status


router = APIRouter(tags=["Exploitation"])


@router.get(
    "/healthz",
    response_model=Health,
    summary="Vivacité",
    description="Le processus répond. Sans authentification, sans dépendance.",
    responses={500: {"model": Problem, "description": "Erreur interne."}},
)
async def healthz() -> Health:
    return Health(status="ok")


@router.get(
    "/readyz",
    response_model=Readiness,
    summary="Prêt à servir",
    description="Les dépendances déclarées répondent. Sans authentification.",
    responses={
        500: {"model": Problem, "description": "Erreur interne."},
        503: {
            "model": ReadinessProblem,
            "description": "Pas prêt : une vérification échoue, ou l'arrêt est en cours.",
        },
    },
)
async def readyz(request: Request) -> Any:
    if request.app.state.shutting_down:
        return problem_response(503, "shutting_down", "Arrêt en cours.", extra={"checks": {}})
    checks: dict[str, str] = await request.app.state.probe.run()
    if any(state != CHECK_OK for state in checks.values()):
        return problem_response(
            503, "not_ready", "Le service n'est pas prêt.", extra={"checks": checks}
        )
    return Readiness(status="ready", checks=checks)
