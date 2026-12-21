#!/usr/bin/env python3
"""Exploitation des abonnements (brique C7) : voir, changer, balayer. Aucun courriel, aucun paiement.

S'exécute avec l'URL du plan de contrôle (``--control-url`` ou ``VORPAL_CONTROL_DATABASE_URL``), comme les
scripts D7 : aucun compte « administrateur Vorpal » n'existe. Chaque changement exige ``--operateur`` (nom
journalisé) et ``--motif``. Un changement fait ici prend effet dans l'API au plus tard après 30 secondes
(cache de la garde d'abonnement et revérification du statut de l'entreprise) ; les sessions de l'entreprise
suspendue sont révoquées tout de suite.

  python scripts/c7_subscription.py list [--json]
  python scripts/c7_subscription.py show --entreprise SLUG [--json]
  python scripts/c7_subscription.py set --entreprise SLUG --operateur NOM --motif TEXTE \\
      [--statut essai|actif|grace|suspendu|resilie] [--echeance AAAA-MM-JJ|aucune] [--delai-grace N]
  python scripts/c7_subscription.py sweep [--operateur NOM] [--dry-run]

``sweep`` matérialise les grâces et suspensions dues (à lancer chaque jour, par exemple avec cron). Il est
idempotent ; ``--dry-run`` dit ce qui serait fait sans rien écrire. Code de sortie 1 en cas d'erreur.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Callable
from datetime import date, datetime

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine

from vorpal.core.errors import VorpalError
from vorpal.plateforme.control.models import ABONNEMENT_STATUTS
from vorpal.plateforme.security.clock import utc_now
from vorpal.plateforme.tenancy.subscription import reference_day
from vorpal.plateforme.tenancy.subscription_apply import ChangeResult
from vorpal.plateforme.tenancy.subscription_report import Overview, overviews
from vorpal.plateforme.tenancy.subscription_service import (
    SYSTEM_OPERATOR,
    UNSET,
    SubscriptionService,
)


def _due(value: str) -> date | None:
    if value.lower() in ("aucune", "none", ""):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("date attendue : AAAA-MM-JJ (ou « aucune »)") from exc


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--control-url", help="URL du plan de contrôle (sinon VORPAL_CONTROL_DATABASE_URL)")
    sub = parser.add_subparsers(dest="command", required=True)
    listing = sub.add_parser("list", help="état de toutes les entreprises")
    listing.add_argument("--json", action="store_true")
    show = sub.add_parser("show", help="état d'une entreprise")
    show.add_argument("--entreprise", required=True, help="slug")
    show.add_argument("--json", action="store_true")
    change = sub.add_parser("set", help="changer statut, échéance ou délai de grâce")
    change.add_argument("--entreprise", required=True, help="slug")
    change.add_argument("--operateur", required=True)
    change.add_argument("--motif", required=True)
    change.add_argument("--statut", choices=ABONNEMENT_STATUTS)
    change.add_argument("--echeance", type=_due, default=UNSET)
    change.add_argument("--delai-grace", type=int, dest="delai_grace_jours")
    sweep = sub.add_parser("sweep", help="matérialiser les grâces et suspensions dues")
    sweep.add_argument("--operateur", default=SYSTEM_OPERATOR)
    sweep.add_argument("--dry-run", action="store_true")
    return parser


def _line(item: Overview) -> str:
    data = item.as_dict()
    due = data["echeance_le"] or "sans échéance"
    note = "" if data["suivi_enregistre"] else " (aucun abonnement enregistré : traitée comme active)"
    mode = "lecture seule" if data["lecture_seule"] else ("accès" if data["acces"] else "REFUSÉ")
    remind = f", rappel {data['rappel']} j" if data["rappel"] else ""
    return (
        f"{item.slug} : entreprise {item.statut_entreprise}, abonnement {data['statut']} "
        f"(enregistré : {data['statut_stocke']}), {due}, {mode}{remind}{note}"
    )


def _result_text(result: ChangeResult, *, dry_run: bool = False) -> str:
    if not result.changed:
        return f"{result.slug} : aucun changement."
    before = result.avant.statut if result.avant else "(aucun)"
    prefix = "[simulation] " if dry_run else ""
    head = (
        f"{prefix}{result.slug} : abonnement {before} -> {result.apres.statut} ; "
        f"entreprise {result.entreprise_avant} -> {result.entreprise_apres} ; "
        f"sessions révoquées : {result.sessions_revoquees} ; événements : {', '.join(result.evenements)}"
    )
    lines = [head]
    if result.effectif.automatique:
        lines.append(
            f"Attention : le statut effectif aujourd'hui est « {result.effectif.statut} » "
            "(échéance ou grâce dépassée) : mettez l'échéance à jour."
        )
    return "\n".join(lines)


def _run(args: argparse.Namespace, engine: Engine, clock: Callable[[], datetime]) -> int:
    today = reference_day(clock())
    service = SubscriptionService(engine, clock=clock)
    if args.command in ("list", "show"):
        items = overviews(engine, today, getattr(args, "entreprise", None))
        if args.json:
            print(json.dumps(items[0].as_dict() if args.command == "show" else [i.as_dict() for i in items],
                             ensure_ascii=False, indent=2))
        else:
            print("\n".join(_line(i) for i in items))
        return 0
    if args.command == "set":
        result = service.update(
            service.find_company_id(args.entreprise), operateur=args.operateur, motif=args.motif,
            statut=args.statut, echeance=args.echeance, delai_grace_jours=args.delai_grace_jours,
        )
        print(_result_text(result))
        return 0
    report = service.sweep(operateur=args.operateur, dry_run=args.dry_run)
    for change in report.changes:
        print(_result_text(change, dry_run=args.dry_run))
    for slug, kind in report.errors:
        print(f"ERREUR {slug} : {kind}", file=sys.stderr)
    if not report.changes and not report.errors:
        print("Balayage : aucun changement.")
    return 1 if report.errors else 0


def main(
    argv: list[str] | None = None,
    *,
    engine: Engine | None = None,
    clock: Callable[[], datetime] = utc_now,
) -> int:
    args = _parser().parse_args(argv)
    if engine is None:
        url = args.control_url or os.environ.get("VORPAL_CONTROL_DATABASE_URL")
        if not url:
            print("ERREUR : URL du plan de contrôle requise (--control-url ou VORPAL_CONTROL_DATABASE_URL).",
                  file=sys.stderr)
            return 1
        engine = create_engine(url)
    try:
        return _run(args, engine, clock)
    except VorpalError as exc:
        print(f"ERREUR : {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
