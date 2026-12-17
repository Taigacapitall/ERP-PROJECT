"""Processus worker de test (G2) : réserve une tâche, annonce « READY », puis se bloque jusqu'à être tué (`kill -9`).

Lancé par ``test_g2_postgres.py`` : ``python -m tests.plateforme.g2_crash_worker <url> <schéma>``.
"""

from __future__ import annotations

import sys
import threading

from sqlalchemy import create_engine

from vorpal.plateforme.jobs.context import HandlerRegistry, JobContext
from vorpal.plateforme.jobs.queue import TaskQueue
from vorpal.plateforme.jobs.worker import Worker
from vorpal.plateforme.settings import JobsSettings


def _block(_ctx: JobContext) -> None:
    sys.stdout.write("READY\n")
    sys.stdout.flush()
    threading.Event().wait()  # jamais libéré : le processus est tué en pleine tâche


def main(url: str, schema: str) -> None:
    engine = create_engine(url, connect_args={"options": f"-csearch_path={schema}"})
    registry = HandlerRegistry()
    registry.register("crash.block", _block)
    worker = Worker(
        control=engine, queue=TaskQueue(engine), registry=registry, tenants=None, settings=JobsSettings(),
        stop=threading.Event(), worker_id="victime",
    )
    worker.run_once()


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
