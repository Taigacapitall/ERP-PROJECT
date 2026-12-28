"""État du service en une commande (G5).

    python scripts/g5_status.py [--api-url http://127.0.0.1:8000] [--disk-path CHEMIN] [--json]
    python scripts/g5_status.py --watch 60 --api-url http://127.0.0.1:8000   # alertes automatiques
    python scripts/g5_status.py --alert          # un seul passage (cron, planificateur de tâches)
    python scripts/g5_status.py --test-alert     # vérifie que les messages arrivent

Lit VORPAL_CONTROL_DATABASE_URL (la clé maître n'est pas nécessaire). Code de sortie : 0 sain,
1 anomalie, 2 configuration absente ou invalide.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import time
from collections.abc import Sequence
from pathlib import Path

import httpx
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from vorpal.plateforme.api.bootstrap import CONTROL_URL_VARIABLE, normalize_database_url
from vorpal.plateforme.api.health import control_database_check
from vorpal.plateforme.backup.policy import stale_companies
from vorpal.plateforme.backup.verification import failed_verifications
from vorpal.plateforme.dashboard.reconcile import reconcile_summary
from vorpal.plateforme.jobs.queue import TaskQueue
from vorpal.plateforme.observability.alerts import Alerter, AlertSettings, deliver
from vorpal.plateforme.security.clock import utc_now

MIN_DISK_FREE = 0.10
MAX_PENDING_SECONDS = 900


def collect(url: str, api_url: str | None, disk_path: str) -> dict[str, str]:
    """Contrôle -> « ok » ou description de l'anomalie (jamais de détail de connexion)."""
    report: dict[str, str] = {}
    try:
        engine = create_engine(normalize_database_url(url))
        try:
            control_database_check(engine).run()
            report["base_de_controle"] = "ok"
            stats = TaskQueue(engine).stats()
            report["taches_mortes"] = "ok" if stats.dead == 0 else f"{stats.dead} tâche(s) échouée(s)"
            age = stats.oldest_pending_seconds or 0
            report["file"] = "ok" if age <= MAX_PENDING_SECONDS else f"attente de {age} s : worker arrêté ?"
            with Session(engine) as db:  # G3
                late, _ = stale_companies(db, utc_now())
                failed = failed_verifications(db)  # G4
                totals = reconcile_summary(db, utc_now())  # F4
            problems = [
                f"{count} {label}"
                for count, label in (
                    (totals.unresolved, "entreprise(s) en écart non corrigé"),
                    (totals.recent_gaps, "entreprise(s) avec un écart depuis 24 h"),
                    (totals.failing, "contrôle(s) en échec"),
                    (totals.overdue, "entreprise(s) sans contrôle depuis 36 h"),
                )
                if count
            ]
            report["reconciliation"] = "ok" if not problems else " ; ".join(problems)
            report["restaurations"] = "ok" if not failed else f"vérification en échec : {len(failed)} entreprise(s)"
            report["sauvegardes"] = "ok" if not late else f"en retard ou absente : {len(late)} entreprise(s)"
        finally:
            engine.dispose()
    except Exception as exc:
        report["base_de_controle"] = f"illisible ou en retard ({type(exc).__name__})"
    try:
        usage = shutil.disk_usage(disk_path)
        free = usage.free / usage.total
        report["disque"] = "ok" if free >= MIN_DISK_FREE else f"seulement {free:.0%} libre"
    except OSError:
        report["disque"] = "chemin illisible"
    if api_url:
        for probe in ("healthz", "readyz"):
            try:
                code = httpx.get(f"{api_url.rstrip('/')}/{probe}", timeout=5).status_code
                report[probe] = "ok" if code == 200 else f"HTTP {code}"
            except httpx.HTTPError as exc:
                report[probe] = f"injoignable ({type(exc).__name__})"
    return report


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="État du service Vorpal.")
    parser.add_argument("--api-url")
    parser.add_argument("--disk-path", default=os.environ.get("VORPAL_DISK_PATH") or ".")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--alert", action="store_true", help="envoie les alertes (un passage)")
    parser.add_argument("--watch", type=int, metavar="SECONDES", help="surveille en boucle et alerte")
    parser.add_argument("--test-alert", action="store_true", help="envoie un message d'essai")
    args = parser.parse_args(argv)
    alerting = args.alert or args.test_alert or args.watch is not None
    if args.watch is not None and args.watch < 10:
        parser.error("--watch : 10 secondes au minimum")
    senders = []
    if alerting:
        try:
            senders = AlertSettings.from_environ(os.environ).senders()
        except ValueError as exc:
            print(exc, file=sys.stderr)
            return 2
        if not senders:
            print("Aucun canal d'alerte : définissez VORPAL_ALERT_WEBHOOK_URL ou VORPAL_ALERT_SMTP_HOST.", file=sys.stderr)
            return 2
    if args.test_alert:
        return 0 if deliver(senders, "[Vorpal] Message d'essai", "Les alertes fonctionnent.") else 1
    url = os.environ.get(CONTROL_URL_VARIABLE, "").strip()
    if not url:
        print(f"{CONTROL_URL_VARIABLE} est absente.", file=sys.stderr)
        return 2
    alerter = None
    if alerting:
        state = os.environ.get("VORPAL_ALERT_STATE_FILE") or str(Path(args.disk_path) / "g5_alertes.json")
        alerter = Alerter(senders, Path(state))
    if alerter is not None and args.watch is not None:
        print(f"surveillance toutes les {args.watch} s (Ctrl+C pour arrêter)", flush=True)
        try:
            while True:
                alerter.handle(collect(url, args.api_url, args.disk_path))
                time.sleep(args.watch)
        except KeyboardInterrupt:
            return 0
    report = collect(url, args.api_url, args.disk_path)
    sent = alerter is None or alerter.handle(report)
    if args.json:
        print(json.dumps(report, ensure_ascii=False))
    else:
        for name, result in report.items():
            print(f"{name:18} {result}")
    return 0 if sent and all(result == "ok" for result in report.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
