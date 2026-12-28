"""CLI d'exploitation de la file (G2) : ``python -m vorpal.plateforme.jobs <commande>``.

    run [--once] [--no-scheduler]   lance le worker (et le planificateur) ; --once : vide l'échu puis s'arrête
    status                          état de la file (statuts, tâches mortes, ancienneté)
    retry <id>                      relance à la main une tâche échouée
    enqueue <type> [--company SLUG] dépose une tâche (le type doit avoir un gestionnaire)

Configuration : VORPAL_CONTROL_DATABASE_URL, VORPAL_ADMIN_DATABASE_URL, VORPAL_MASTER_KEY(S), VORPAL_JOBS_*.
Aucun secret n'est affiché. Code de sortie : 0 succès, 1 refus ou échec, 2 configuration absente ou invalide.
"""

from __future__ import annotations

import argparse
import os
import signal
import sys
import threading
from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from vorpal.core.errors import VorpalError
from vorpal.plateforme.backup.jobs import backup_schedules, verification_schedules
from vorpal.plateforme.control.models import Entreprise
from vorpal.plateforme.dashboard.contract import default_projectors
from vorpal.plateforme.dashboard.jobs import dashboard_schedules
from vorpal.plateforme.dashboard.reconcile import reconcile_schedules
from vorpal.plateforme.jobs.compose import JobsServices, build_services
from vorpal.plateforme.jobs.handlers import default_schedules
from vorpal.plateforme.jobs.worker import Worker
from vorpal.plateforme.observability.logging import configure_logging
from vorpal.plateforme.tenancy.changes_ops import scrub


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m vorpal.plateforme.jobs", description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="lance le worker")
    run.add_argument("--once", action="store_true", help="vide les tâches échues puis s'arrête")
    run.add_argument("--no-scheduler", action="store_true", help="n'exécute pas le planificateur")
    sub.add_parser("status", help="état de la file")
    retry = sub.add_parser("retry", help="relance une tâche échouée")
    retry.add_argument("task_id")
    enqueue = sub.add_parser("enqueue", help="dépose une tâche")
    enqueue.add_argument("type")
    enqueue.add_argument("--company", metavar="SLUG", help="entreprise ciblée (slug)")
    return parser


def _run(services: JobsServices, args: argparse.Namespace) -> int:
    stop = threading.Event()
    for signum in (signal.SIGTERM, signal.SIGINT):
        signal.signal(signum, lambda *_: stop.set())  # arrêt propre : la boucle finit ou rend la tâche en cours
    scheduler = None if args.no_scheduler else services.scheduler
    if scheduler is not None:
        scheduler.sync(default_schedules(services.settings) + backup_schedules() + verification_schedules())
        scheduler.sync(dashboard_schedules(default_projectors()))  # F1
        scheduler.sync(reconcile_schedules(default_projectors()))  # F4
    worker = Worker(
        control=services.control, queue=services.queue, registry=services.registry, tenants=services.tenants,
        settings=services.settings, scheduler=scheduler, stop=stop,
    )  # fmt: skip
    print(f"worker {worker.worker_id} démarré (types : {', '.join(services.registry.types())})")
    executed = worker.run(until_idle=args.once)
    print(f"worker arrêté, {executed} tâche(s) exécutée(s)")
    return 0


def _status(services: JobsServices) -> int:
    stats = services.queue.stats()
    print("statuts :", ", ".join(f"{k}={v}" for k, v in sorted(stats.by_status.items())) or "(file vide)")
    print(f"mortes (echouee) : {stats.dead}")
    print("plus ancienne tâche échue en attente :", "-" if stats.oldest_pending_seconds is None else f"{stats.oldest_pending_seconds} s")
    return 0


def _enqueue(services: JobsServices, args: argparse.Namespace) -> int:
    if services.registry.get(args.type) is None:
        print(f"Type inconnu : {args.type!r} (connus : {', '.join(services.registry.types())}).", file=sys.stderr)
        return 1
    entreprise_id = None
    if args.company:
        with Session(services.control) as db:
            entreprise_id = db.execute(select(Entreprise.id).where(Entreprise.slug == args.company)).scalar_one_or_none()
        if entreprise_id is None:
            print(f"Entreprise inconnue : {args.company!r}.", file=sys.stderr)
            return 1
    made = services.queue.enqueue(args.type, entreprise_id=entreprise_id)
    print(("tâche déposée : " if made.created else "tâche active existante : ") + made.task.id)
    return 0


def _retry(services: JobsServices, args: argparse.Namespace) -> int:
    if not services.queue.retry(args.task_id):
        print("Tâche introuvable ou non échouée : rien à relancer.", file=sys.stderr)
        return 1
    print("tâche remise en file")
    return 0


def main(argv: Sequence[str] | None = None, env: dict[str, str] | None = None) -> int:
    args = _parser().parse_args(argv)
    # G5 : journaux JSON ; les commandes ponctuelles gardent stdout pour leur résultat.
    configure_logging(env, stream=sys.stdout if args.command == "run" else sys.stderr)
    try:
        services = build_services(dict(os.environ) if env is None else env)
    except VorpalError as exc:
        print(f"Configuration invalide : {scrub(exc.message)}", file=sys.stderr)
        return 2
    try:
        if args.command == "run":
            return _run(services, args)
        if args.command == "status":
            return _status(services)
        if args.command == "enqueue":
            return _enqueue(services, args)
        return _retry(services, args)
    except VorpalError as exc:
        print(scrub(exc.message), file=sys.stderr)
        return 1
    finally:
        services.close()


if __name__ == "__main__":
    sys.exit(main())
