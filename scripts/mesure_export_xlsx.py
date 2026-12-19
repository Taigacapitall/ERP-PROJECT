#!/usr/bin/env python3
"""Mesure (D8 lot B) : durée et mémoire de la fabrication d'un classeur de factures.

Usage : python scripts/mesure_export_xlsx.py [nombre de lignes, défaut 50000]
Sans seuil : la sortie est CONSIGNÉE dans le rapport, elle ne fait échouer rien (les chiffres dépendent de la
machine). Mesure le fabricant seul (``build_workbook``) sur des lignes réalistes, sans base de données.
"""

from __future__ import annotations

import resource
import sys
import time
import tracemalloc
from datetime import date, timedelta
from decimal import Decimal

from vorpal.plateforme.exports.invoices import INVOICE_COLUMNS, SHEET_TITLE
from vorpal.plateforme.exports.xlsx import build_workbook


def rows(count: int):  # type: ignore[no-untyped-def]
    start = date(2026, 1, 1)
    for i in range(count):
        total = Decimal(i % 9973) + Decimal("0.25")
        yield [
            f"FA-2026-{i:06d}", "vente", "Certifiée", f"Client numéro {i % 500}",
            start + timedelta(days=i % 365), start + timedelta(days=30 + i % 365), "USD",
            total, total * Decimal("0.16"), total * Decimal("1.16"), Decimal("0.00"), Decimal("0.00"),
            total * Decimal("1.16"), i % 90,
        ]  # fmt: skip


def main() -> int:
    count = int(sys.argv[1]) if len(sys.argv) > 1 else 50_000
    # Passe 1 : durée, SANS tracemalloc (qui ralentit fortement l'exécution).
    started = time.perf_counter()
    content = build_workbook(INVOICE_COLUMNS, rows(count), sheet_title=SHEET_TITLE, max_rows=count)
    elapsed = time.perf_counter() - started
    # Passe 2 : pic de mémoire Python, avec tracemalloc.
    tracemalloc.start()
    build_workbook(INVOICE_COLUMNS, rows(count), sheet_title=SHEET_TITLE, max_rows=count)
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    resident = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    print(f"lignes : {count}")
    print(f"durée (sans tracemalloc) : {elapsed:.2f} s")
    print(f"taille du fichier : {len(content) / 1024 / 1024:.2f} Mio")
    print(f"pic mémoire Python (tracemalloc) : {peak / 1024 / 1024:.1f} Mio")
    print(f"mémoire résidente maximale du processus (ru_maxrss) : {resident / 1024:.0f} Mio")
    return 0


if __name__ == "__main__":
    sys.exit(main())
