"""Export ``.xlsx`` des factures (D8 lot B) : mêmes données que ``export.csv``, typées.

Les lignes viennent du CSV que fabrique déjà la façade Ventes (``invoices_csv``) : mêmes filtres, mêmes
droits, même plafond, mêmes cellules texte neutralisées (``neutralize_cell`` s'applique donc UNE fois, côté
module, comme pour le CSV). Ce module ne fait que retyper chaque colonne (dates, montants, entier) pour que
le tableur calcule dessus. Il n'importe aucun module métier (R1).
"""

from __future__ import annotations

import csv
import io
from collections.abc import Iterator
from datetime import date
from decimal import Decimal, InvalidOperation

from vorpal.plateforme.exports.xlsx import (
    XLSX_MAX_ROWS,
    CellValue,
    Column,
    XlsxFormatError,
    build_workbook,
)

#: Les 14 colonnes de ``export.csv`` (mêmes noms techniques : décision D8-5), avec leur type de cellule.
INVOICE_COLUMNS: tuple[Column, ...] = (
    Column("numero", "text"),
    Column("type", "text"),
    Column("statut", "text"),
    Column("client", "text"),
    Column("date", "date"),
    Column("echeance", "date"),
    Column("devise", "text"),
    Column("total_ht", "amount"),
    Column("total_tva", "amount"),
    Column("total_ttc", "amount"),
    Column("avoirs", "amount"),
    Column("paye", "amount"),
    Column("solde_net", "amount"),
    Column("jours_retard", "integer"),
)

SHEET_TITLE = "Factures"


def _typed(column: Column, raw: str) -> CellValue:
    if raw == "":
        return None
    try:
        if column.kind == "date":
            return date.fromisoformat(raw)
        if column.kind == "amount":
            return Decimal(raw)
        if column.kind == "integer":
            return int(raw)
    except (ValueError, InvalidOperation) as exc:
        raise XlsxFormatError(f"Colonne « {column.header} » : valeur CSV invalide {raw!r}.") from exc
    return raw


def rows_from_csv(csv_text: str) -> Iterator[list[CellValue]]:
    """Relit le CSV des factures et rend les lignes de données typées (l'en-tête est vérifié, pas rendu)."""
    reader = csv.reader(io.StringIO(csv_text, newline=""), delimiter=";")
    header = next(reader, None)
    expected = [column.header for column in INVOICE_COLUMNS]
    if header != expected:
        raise XlsxFormatError(f"En-tête CSV inattendu : {header!r} (attendu {expected!r}).")
    for raw_row in reader:
        if len(raw_row) != len(INVOICE_COLUMNS):
            raise XlsxFormatError(f"Ligne CSV de {len(raw_row)} colonnes (attendu {len(INVOICE_COLUMNS)}).")
        yield [_typed(column, raw) for column, raw in zip(INVOICE_COLUMNS, raw_row, strict=True)]


def invoices_workbook(csv_text: str, *, max_rows: int = XLSX_MAX_ROWS) -> bytes:
    """Classeur des factures à partir du CSV de la façade Ventes."""
    return build_workbook(INVOICE_COLUMNS, rows_from_csv(csv_text), sheet_title=SHEET_TITLE, max_rows=max_rows)
