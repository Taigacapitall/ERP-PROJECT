"""Plafonds de la lecture (cahier §5.8, décisions L-4, L-5 et L-10)."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Limits:
    max_file_bytes: int = 10 * 1024 * 1024
    max_rows: int = 50_000  # lignes de données de TOUT le fichier, en-têtes exclus
    max_columns: int = 100
    max_cell_chars: int = 10_000
    max_total_chars: int = 20_000_000
    max_sheets: int = 50
    max_seconds: float = 20.0
    max_zip_entries: int = 1_000
    max_entry_bytes: int = 80 * 1024 * 1024
    max_unzipped_bytes: int = 100 * 1024 * 1024
    max_ratio: int = 100
    ratio_floor_bytes: int = 1024 * 1024  # en dessous, le taux de compression n'est pas significatif
    max_xml_depth: int = 64
    max_row_elements: int = 50_000
    max_xml_text: int = 200_000
    max_shared_strings: int = 1_000_000


DEFAULT_LIMITS = Limits()
