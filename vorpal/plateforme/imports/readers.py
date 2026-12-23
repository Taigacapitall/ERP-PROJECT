"""Lecture sécurisée d'un fichier ``.xlsx``, ``.xlsm`` ou ``.csv`` (brique H1, cahier §5.8).

Bibliothèque PURE : ni HTTP, ni base, ni fichier temporaire. Octets en entrée, ``Document`` en sortie :
feuilles, en-têtes, lignes en **chaînes** et avertissements. Tout fichier est tenu pour hostile et, au moindre
doute, refusé par ``ImportRefused`` (code stable).

* La première ligne d'une feuille est l'en-tête ; les lignes vides de fin sont ignorées, les lignes vides
  intermédiaires sont conservées (la ligne ``rows[i]`` est la ligne ``i + 2`` de la feuille).
* Les formules ne sont jamais évaluées, les macros jamais exécutées ni conservées.
* Les valeurs ne sont pas modifiées : la neutralisation des formules relève de l'export.
"""

from __future__ import annotations

import csv
import io
import math
import re
import time
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from datetime import time as clock_time
from decimal import Decimal
from itertools import islice
from typing import Any, Literal

from vorpal.plateforme.imports.archive import ArchiveReport, check_deadline, inspect_archive
from vorpal.plateforme.imports.errors import ImportRefused
from vorpal.plateforme.imports.limits import DEFAULT_LIMITS, Limits

FileFormat = Literal["xlsx", "xlsm", "csv"]
Row = tuple[str, ...]
WarningCode = Literal["macros_ignored", "formulas_without_value", "formula_errors", "precision_risk"]

WARNINGS: dict[WarningCode, str] = {
    "macros_ignored": (
        "Le classeur contient des macros : elles ne sont ni exécutées ni conservées. "
        "Leur logique devra être reproduite par des fonctions du logiciel."
    ),
    "formulas_without_value": (
        "Des formules n'ont pas de valeur enregistrée : ces cellules sont vides. "
        "Ouvrez le classeur dans un tableur, recalculez et enregistrez-le."
    ),
    "formula_errors": "Des cellules contiennent une erreur de calcul (#REF!, #DIV/0!...).",
    "precision_risk": (
        "Des nombres dépassent 15 chiffres significatifs : vérifiez-les, ils ont pu être arrondis."
    ),
}

_MAX_SIGNIFICANT = 15
_SNIFF_ROWS = 200
_OLE_SIGNATURE = b"\xd0\xcf\x11\xe0"
_FORBIDDEN_CONTROLS = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f]")
_NO_SEPARATOR = "\x1f"  # caractère refusé plus haut : une seule colonne


@dataclass(frozen=True)
class Sheet:
    name: str  # vide pour un CSV
    headers: Row
    rows: tuple[Row, ...]  # les ``keep_rows`` premières lignes de données (toutes si ``None``)
    row_count: int  # nombre total de lignes de données


@dataclass(frozen=True)
class ImportWarning:
    code: WarningCode
    message: str


@dataclass(frozen=True)
class Document:
    format: FileFormat
    sheets: tuple[Sheet, ...]
    warnings: tuple[ImportWarning, ...]


def _unsupported(detail: str) -> ImportRefused:
    return ImportRefused("unsupported_file_type", detail, 415)


def _unreadable(detail: str = "Le fichier est illisible ou endommagé.") -> ImportRefused:
    return ImportRefused("file_unreadable", detail)


def detect_format(data: bytes, filename: str) -> FileFormat:
    """Extension ET contenu doivent concorder (L-6)."""
    extension = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if data.startswith(_OLE_SIGNATURE):
        raise _unsupported("Format Excel ancien (.xls) ou classeur chiffré : non pris en charge.")
    zipped = data.startswith(b"PK")
    if extension == "csv" and not zipped:
        return "csv"
    if extension in ("xlsx", "xlsm") and data.startswith(b"PK\x03\x04"):
        return "xlsx" if extension == "xlsx" else "xlsm"
    raise _unsupported("Seuls les fichiers .xlsx, .xlsm et .csv conformes à leur extension sont acceptés.")


class _Budget:
    """Plafonds communs à toutes les feuilles d'un fichier."""

    def __init__(self, limits: Limits, deadline: float, keep_rows: int | None) -> None:
        self.limits = limits
        self.deadline = deadline
        self.keep_rows = keep_rows
        self.rows = 0
        self.chars = 0

    def sheet(self, name: str, raw: Iterable[Sequence[str]]) -> Sheet:
        limits = self.limits
        headers: Row = ()
        kept: list[Row] = []
        count = 0  # lignes de données jusqu'à la dernière ligne NON vide
        width = 0
        for index, cells in enumerate(raw):
            if index % 256 == 0:
                check_deadline(self.deadline)
            # Une ligne placée très loin (mise en forme jusqu'au bas de la feuille) coûte à parcourir.
            if index > 4 * limits.max_rows + 1:
                raise ImportRefused("too_many_rows", "La feuille s'étend sur trop de lignes.")
            last = len(cells)
            while last and not cells[last - 1]:
                last -= 1
            if not last:
                continue
            if last > limits.max_columns:
                raise ImportRefused(
                    "too_many_columns", f"Plus de {limits.max_columns} colonnes : fichier refusé."
                )
            row = tuple(cells[:last])
            for value in row:
                if len(value) > limits.max_cell_chars:
                    raise ImportRefused(
                        "cell_too_long", f"Une cellule dépasse {limits.max_cell_chars} caractères."
                    )
                self.chars += len(value)
            if self.chars > limits.max_total_chars:
                raise ImportRefused("file_too_large", "Le fichier contient trop de texte.", 413)
            width = max(width, last)
            if index == 0:
                headers = row
                continue
            if self.rows + index > limits.max_rows:
                raise ImportRefused("too_many_rows", f"Plus de {limits.max_rows} lignes : fichier refusé.")
            room = None if self.keep_rows is None else self.keep_rows - len(kept)
            blanks = index - 1 - count
            kept.extend([()] * (blanks if room is None else max(0, min(blanks, room))))
            if self.keep_rows is None or len(kept) < self.keep_rows:
                kept.append(row)
            count = index
        self.rows += count

        def pad(row: Row) -> Row:
            return row + ("",) * (width - len(row))

        return Sheet(name, pad(headers), tuple(pad(row) for row in kept), count)


# -- CSV ------------------------------------------------------------------------------------------
def _decode(data: bytes) -> str:
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            text = data.decode("cp1252")
        except UnicodeDecodeError as exc:
            raise _unreadable("Encodage non reconnu : enregistrez le fichier en UTF-8.") from exc
    if _FORBIDDEN_CONTROLS.search(text):
        raise _unreadable("Le fichier contient des caractères binaires : ce n'est pas un CSV.")
    return text


def _records(text: str, delimiter: str) -> Iterator[list[str]]:
    return csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, strict=True)


def _separator(text: str) -> str:
    """``;``, ``,`` ou tabulation. Plusieurs lectures plausibles : refus (L-9)."""
    candidates: list[tuple[str, bool]] = []
    errors = 0
    for delimiter in (";", ",", "\t"):
        try:
            sample = list(islice(_records(text, delimiter), _SNIFF_ROWS))
        except csv.Error:
            errors += 1
            continue
        if sample and len(sample[0]) > 1:
            regular = all(len(row) == len(sample[0]) for row in sample if row)
            candidates.append((delimiter, regular))
    if errors == 3:
        raise _unreadable("CSV mal formé (guillemets).")
    if len(candidates) > 1:
        candidates = [c for c in candidates if c[1]]
        if len(candidates) != 1:
            raise ImportRefused(
                "ambiguous_separator", "Impossible de déterminer le séparateur de colonnes sans ambiguïté."
            )
    return candidates[0][0] if candidates else _NO_SEPARATOR


def _read_csv(data: bytes, budget: _Budget) -> Sheet:
    text = _decode(data)
    try:
        return budget.sheet("", _records(text, _separator(text)))
    except csv.Error as exc:
        raise _unreadable("CSV mal formé (guillemets ou cellule démesurée).") from exc


# -- classeurs ------------------------------------------------------------------------------------
def _number(value: int | float, warnings: set[WarningCode]) -> str:
    if isinstance(value, float) and not math.isfinite(value):
        raise _unreadable("Le classeur contient un nombre hors limites.")
    number = Decimal(repr(value))
    digits = "".join(str(d) for d in number.as_tuple().digits).strip("0")
    if len(digits) > _MAX_SIGNIFICANT:
        warnings.add("precision_risk")
    text = format(number, "f")  # jamais de notation exponentielle
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return "0" if text == "-0" else text


def _cell(value: Any, warnings: set[WarningCode]) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, int | float):
        return _number(value, warnings)
    if isinstance(value, datetime):
        return value.date().isoformat() if value.time() == clock_time.min else value.isoformat()
    if isinstance(value, date | clock_time):
        return value.isoformat()
    if isinstance(value, timedelta):
        minutes, seconds = divmod(int(value.total_seconds()), 60)
        hours, minutes = divmod(minutes, 60)
        return f"{hours:02d}:{minutes:02d}:{seconds:02d}"
    raise _unreadable("Le classeur contient une valeur d'un type inconnu.")


def _rows(worksheet: Any, warnings: set[WarningCode]) -> Iterator[list[str]]:
    for cells in worksheet.iter_rows():
        row: list[str] = []
        for cell in cells:
            if getattr(cell, "data_type", "") == "e":
                warnings.add("formula_errors")
            row.append(_cell(cell.value, warnings))
        yield row


def _read_workbook(data: bytes, budget: _Budget, warnings: set[WarningCode]) -> tuple[Sheet, ...]:
    try:
        import openpyxl
        from openpyxl.xml import DEFUSEDXML
    except ImportError as exc:
        raise ImportRefused("service_unavailable", "La lecture Excel n'est pas installée.", 503) from exc
    if DEFUSEDXML is not True:  # sans defusedxml, openpyxl n'est pas protégé : on ne lit pas
        raise ImportRefused("service_unavailable", "La lecture Excel n'est pas sécurisée.", 503)
    try:
        workbook = openpyxl.load_workbook(
            io.BytesIO(data), read_only=True, data_only=True, keep_vba=False, keep_links=False
        )
        try:
            worksheets = workbook.worksheets
            if len(worksheets) > budget.limits.max_sheets:
                raise _unreadable("Le classeur contient trop de feuilles.")
            sheets: list[Sheet] = []
            for worksheet in worksheets:
                worksheet.reset_dimensions()  # les dimensions annoncées peuvent mentir
                sheets.append(budget.sheet(worksheet.title, _rows(worksheet, warnings)))
            return tuple(sheets)
        finally:
            workbook.close()
    except ImportRefused:
        raise
    except Exception as exc:  # tout échec d'openpyxl sur un fichier hostile
        raise _unreadable() from exc


def read_file(
    data: bytes,
    filename: str,
    *,
    keep_rows: int | None = None,
    limits: Limits = DEFAULT_LIMITS,
) -> Document:
    """Lit un fichier ou le refuse (``ImportRefused``). ``filename`` ne sert qu'à l'extension."""
    if len(data) > limits.max_file_bytes:
        raise ImportRefused("file_too_large", "Le fichier dépasse 10 Mo.", 413)
    if not data:
        raise _unreadable("Le fichier est vide.")
    kind = detect_format(data, filename)
    deadline = time.monotonic() + limits.max_seconds
    budget = _Budget(limits, deadline, keep_rows)
    warnings: set[WarningCode] = set()
    sheets: tuple[Sheet, ...]
    if kind == "csv":
        sheets = (_read_csv(data, budget),)
    else:
        report: ArchiveReport = inspect_archive(data, limits, deadline)
        if report.has_macros:
            if kind == "xlsx":
                raise _unsupported("Un fichier .xlsx ne peut pas contenir de macros.")
            warnings.add("macros_ignored")
        if report.formulas_without_value:
            warnings.add("formulas_without_value")
        sheets = _read_workbook(data, budget, warnings)
    return Document(kind, sheets, tuple(ImportWarning(c, WARNINGS[c]) for c in sorted(warnings)))
