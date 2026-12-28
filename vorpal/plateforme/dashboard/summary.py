"""Lecture du tableau de bord (F3) : agrégats, état du projecteur et journal. Jamais une table de module.

Trois états distincts (F3-4) : ``disponible`` (un zéro est un vrai zéro), ``en_calcul`` (jamais
construit, ou version différente du code) et ``non_disponible`` (source absente).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import func, inspect, select
from sqlalchemy.engine import Connection, Engine

from vorpal.plateforme.audit.changes import ChangeRow
from vorpal.plateforme.dashboard import aggregates as agg
from vorpal.plateforme.dashboard.contract import Projector
from vorpal.plateforme.dashboard.schema import Aggregate, ProjectorState, Reject

PERIODS = ("jour", "semaine", "mois", "annee")
MONTHS_SHOWN = 6
_ZERO = Decimal("0.0000")
_PERIOD_MEASURES = (agg.SALES_HT, agg.SALES_TTC, agg.CREDIT_HT, agg.CREDIT_TTC, agg.COLLECTED)


def period_start(period: str, today: date) -> date:
    """Début de la période en cours ; elle s'arrête toujours à ``today``."""
    if period == "jour":
        return today
    if period == "semaine":
        return today - timedelta(days=today.weekday())  # lundi
    if period == "mois":
        return today.replace(day=1)
    if period == "annee":
        return today.replace(month=1, day=1)
    raise ValueError(f"Période inconnue : {period!r}.")


def last_months(today: date, count: int = MONTHS_SHOWN) -> list[date]:
    """Premiers jours des ``count`` derniers mois, le mois en cours en dernier."""
    index = today.year * 12 + today.month - 1
    return [date(i // 12, i % 12 + 1, 1) for i in range(index - count + 1, index + 1)]


@dataclass(frozen=True)
class SalesStatus:
    state: str
    updated_at: datetime | None = None
    up_to_date: bool = False
    rejected: bool = False
    failed: bool = False


def _status(conn: Connection, projector: Projector) -> SalesStatus:
    if not inspect(conn).has_table(ProjectorState.__tablename__):
        return SalesStatus("non_disponible")
    s = ProjectorState
    row = conn.execute(
        select(s.version, s.curseur, s.maj_le, s.derniere_erreur).where(s.nom == projector.name)
    ).one_or_none()
    if row is None or row.version != projector.version:
        return SalesStatus("en_calcul", failed=bool(row is not None and row.derniere_erreur))
    pending = conn.execute(
        select(func.count())
        .select_from(ChangeRow)
        .where(ChangeRow.seq > row.curseur, ChangeRow.entity_type.in_(sorted(projector.entity_types)))
    ).scalar_one()
    rejects = conn.execute(
        select(func.count()).select_from(Reject).where(Reject.projecteur == projector.name)
    ).scalar_one()
    failed = row.derniere_erreur is not None
    return SalesStatus(
        "disponible",
        # Après un échec, ``maj_le`` date l'échec et non les chiffres : on ne l'affiche pas.
        updated_at=None if failed else row.maj_le,
        up_to_date=not pending and not failed,
        rejected=bool(rejects),
        failed=failed,
    )


def _text(value: Decimal) -> str:
    return f"{value:f}"


def _currencies(conn: Connection, today: date, start: date) -> list[dict[str, Any]]:
    a = Aggregate
    known = conn.execute(
        select(a.devise).where(a.projecteur == agg.PROJECTOR_NAME).distinct().order_by(a.devise)
    ).scalars().all()
    months = last_months(today)
    since = min(start, months[0])
    amounts: dict[tuple[str, str], Decimal] = {}
    counts: dict[tuple[str, str], int] = {}
    monthly: dict[tuple[str, date], Decimal] = {}
    for measure in _PERIOD_MEASURES:
        for total in agg.daily_totals(conn, measure, since, today):
            if total.day >= start:
                slot = (total.currency, measure)
                amounts[slot] = amounts.get(slot, _ZERO) + total.amount
                counts[slot] = counts.get(slot, 0) + total.count
            sign = {agg.SALES_HT: 1, agg.CREDIT_HT: -1}.get(measure)
            if sign is not None and total.day >= months[0]:
                key = (total.currency, total.day.replace(day=1))
                monthly[key] = monthly.get(key, _ZERO) + sign * total.amount
    aging = {(b.currency, b.bucket): b for b in agg.receivables_aging(conn, today)}

    result: list[dict[str, Any]] = []
    for currency in known:  # une devise n'est jamais additionnée à une autre

        def amount(measure: str, currency: str = currency) -> Decimal:
            return amounts.get((currency, measure), _ZERO)

        buckets = []
        owed, late, open_count = _ZERO, _ZERO, 0
        for code, _ in agg.AGING_BUCKETS:
            found = aging.get((currency, code))
            value, number = (found.amount, found.count) if found else (_ZERO, 0)
            owed += value
            open_count += number
            if code != "non_echu":
                late += value
            buckets.append({"code": code, "montant": _text(value), "nombre": number})
        result.append(
            {
                "devise": currency,
                "ca_ht": _text(amount(agg.SALES_HT)),
                "ca_ttc": _text(amount(agg.SALES_TTC)),
                "avoirs_ht": _text(amount(agg.CREDIT_HT)),
                "avoirs_ttc": _text(amount(agg.CREDIT_TTC)),
                "ca_net_ht": _text(amount(agg.SALES_HT) - amount(agg.CREDIT_HT)),
                "ca_net_ttc": _text(amount(agg.SALES_TTC) - amount(agg.CREDIT_TTC)),
                "encaissements": _text(amount(agg.COLLECTED)),
                "nombre_factures": counts.get((currency, agg.SALES_HT), 0),
                "nombre_avoirs": counts.get((currency, agg.CREDIT_HT), 0),
                "nombre_paiements": counts.get((currency, agg.COLLECTED), 0),
                "creances": {
                    "total": _text(owed),
                    "echu": _text(late),
                    "nombre": open_count,
                    "tranches": buckets,
                },
                "mensuel": [
                    {"mois": m.strftime("%Y-%m"), "ca_net_ht": _text(monthly.get((currency, m), _ZERO))}
                    for m in months
                ],
            }
        )
    return result


def read_sales(
    engine: Engine, projector: Projector, period: str, today: date
) -> tuple[SalesStatus, list[dict[str, Any]]]:
    """État et chiffres lus dans UNE vue cohérente de la base."""
    start = period_start(period, today)
    with engine.connect() as conn:
        if engine.dialect.name == "postgresql":
            conn = conn.execution_options(isolation_level="REPEATABLE READ")
        status = _status(conn, projector)
        currencies = _currencies(conn, today, start) if status.state == "disponible" else []
    return status, currencies
