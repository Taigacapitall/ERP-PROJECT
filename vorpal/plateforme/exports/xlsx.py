"""Fabricant de classeur ``.xlsx`` (D8 lot B) : des lignes simples en entrée, des octets en sortie.

Aucune règle métier ici : le module reçoit des colonnes typées et des valeurs Python (chaînes, dates,
décimaux, entiers) et ne dépend ni de FastAPI ni des modules métier (R1). Il impose, pour que le fichier ne
puisse jamais exécuter ni tromper un tableur :

* **le texte reste du texte** : chaque chaîne est écrite avec le type « texte » forcé, y compris celle qui
  commence par ``=`` (openpyxl en ferait sinon une formule, même en mode écriture seule) ; ni formule, ni
  macro, ni lien externe ne sont jamais produits ;
* **les montants sont des nombres** (cellules numériques, format d'affichage fixe) tant qu'un nombre à
  virgule flottante les représente sans perte ; au-delà de 15 chiffres significatifs, le montant est écrit en
  **texte exact** (jamais arrondi) ;
* **le texte est assaini, pas interprété** : un retour chariot (CR ou CRLF) devient un saut de ligne (le XML
  ne conserve pas un CR littéral) et les caractères de contrôle interdits dans un classeur (``\\x00``…) sont
  retirés, sans quoi openpyxl refuserait la cellule ;
* **les dates sont des cellules date**, le nombre de lignes est plafonné et le classeur est écrit en mode
  **écriture seule** (mémoire bornée).

La dépendance ``openpyxl`` (extra ``xlsx``) est importée à la demande : l'API démarre sans elle.
"""

from __future__ import annotations

import io
from collections.abc import Iterable, Sequence
from contextlib import suppress
from dataclasses import dataclass
from datetime import date, datetime, time
from decimal import Decimal
from importlib.util import find_spec
from typing import Any, Literal

#: Type de contenu d'un classeur Office Open XML.
XLSX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
#: Plafond de lignes de données (en-tête exclu) : décision D8-6 (comme l'import du cahier §5.8).
XLSX_MAX_ROWS = 50_000
#: Au-delà, un nombre à virgule flottante (double) ne représente plus fidèlement un montant décimal.
MAX_SIGNIFICANT_DIGITS = 15
#: Format d'affichage des montants : n'arrondit JAMAIS la valeur stockée, seulement ce qui est montré.
AMOUNT_FORMAT = "#,##0.00"
DATE_FORMAT = "yyyy-mm-dd"
INTEGER_FORMAT = "0"

ColumnKind = Literal["text", "date", "amount", "integer"]
CellValue = str | date | Decimal | int | None


class XlsxError(Exception):
    """Base des erreurs du fabricant de classeur."""


class XlsxUnavailableError(XlsxError):
    """La bibliothèque ``openpyxl`` (extra ``xlsx``) n'est pas installée sur ce serveur."""


class XlsxTooLargeError(XlsxError):
    """Plus de lignes que le plafond : rien n'est produit."""

    def __init__(self, max_rows: int) -> None:
        super().__init__(f"Export trop volumineux (plus de {max_rows} lignes) : affinez les filtres.")
        self.max_rows = max_rows


class XlsxFormatError(XlsxError):
    """Une valeur ne correspond pas au type de sa colonne (erreur de programmation, pas de l'utilisateur)."""


@dataclass(frozen=True)
class Column:
    """Une colonne : son en-tête (texte) et le type des cellules de données."""

    header: str
    kind: ColumnKind


def clean_text(value: str) -> str:
    """Assainit un texte de cellule : CR/CRLF -> LF, caractères de contrôle interdits retirés."""
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE

    return ILLEGAL_CHARACTERS_RE.sub("", value.replace("\r\n", "\n").replace("\r", "\n"))


def is_available() -> bool:
    """Vrai si ``openpyxl`` est installé (sans l'importer)."""
    return find_spec("openpyxl") is not None


def amount_fits_a_number(value: Decimal) -> bool:
    """Vrai si ``value`` s'écrit en cellule numérique SANS perte (15 chiffres significatifs au plus).

    Le test est double : le nombre de chiffres significatifs (zéros de fin ignorés) ET l'aller-retour par
    ``float`` (``0.1`` passe, ``12345678901234567890.12`` non).
    """
    if not value.is_finite():
        return False
    if len(value.normalize().as_tuple().digits) > MAX_SIGNIFICANT_DIGITS:
        return False
    return Decimal(repr(float(value))) == value


def build_workbook(
    columns: Sequence[Column],
    rows: Iterable[Sequence[CellValue]],
    *,
    sheet_title: str = "Export",
    max_rows: int = XLSX_MAX_ROWS,
) -> bytes:
    """Fabrique un classeur d'une feuille (en-têtes puis lignes) et rend ses octets.

    Lève ``XlsxUnavailableError`` (extra absent), ``XlsxTooLargeError`` (plus de ``max_rows`` lignes de
    données : rien n'est produit) ou ``XlsxFormatError`` (valeur incompatible avec sa colonne).
    """
    try:
        from openpyxl import Workbook
        from openpyxl.cell import WriteOnlyCell
    except ImportError as exc:
        raise XlsxUnavailableError("La bibliothèque openpyxl n'est pas installée.") from exc

    workbook = Workbook(write_only=True)
    workbook.properties.creator = "Vorpal Business Management"
    workbook.properties.title = sheet_title
    sheet = workbook.create_sheet(title=sheet_title)
    try:

        def text_cell(value: str) -> Any:
            cell = WriteOnlyCell(sheet, value=clean_text(value))
            cell.data_type = "s"  # FORCÉ : jamais de formule, même pour « =1+1 »
            return cell

        def number_cell(value: float | int, number_format: str) -> Any:
            cell = WriteOnlyCell(sheet, value=value)
            cell.number_format = number_format
            return cell

        def date_cell(value: date) -> Any:
            cell = WriteOnlyCell(sheet, value=datetime.combine(value, time.min))  # minuit : une date pure
            cell.number_format = DATE_FORMAT
            return cell

        def convert(column: Column, value: CellValue) -> Any:
            if value is None or value == "":
                return None
            if column.kind == "text" and isinstance(value, str):
                return text_cell(value)
            if column.kind == "date" and isinstance(value, date):
                return date_cell(value)
            if column.kind == "amount" and isinstance(value, Decimal) and value.is_finite():
                if amount_fits_a_number(value):
                    return number_cell(float(value), AMOUNT_FORMAT)
                return text_cell(format(value, "f"))  # texte exact : aucune perte de précision
            if column.kind == "integer" and isinstance(value, int) and not isinstance(value, bool):
                return number_cell(value, INTEGER_FORMAT)
            raise XlsxFormatError(
                f"Colonne « {column.header} » ({column.kind}) : valeur {value!r} de type {type(value).__name__} refusée."
            )

        sheet.append([text_cell(column.header) for column in columns])
        count = 0
        for row in rows:
            count += 1
            if count > max_rows:
                raise XlsxTooLargeError(max_rows)
            if len(row) != len(columns):
                raise XlsxFormatError(f"Ligne {count} : {len(row)} cellules pour {len(columns)} colonnes.")
            sheet.append([convert(column, value) for column, value in zip(columns, row, strict=True)])
        buffer = io.BytesIO()
        workbook.save(buffer)
        return buffer.getvalue()
    finally:
        # Sur une erreur en cours d'écriture, la feuille doit être fermée proprement (sinon le générateur
        # d'openpyxl se ferme plus tard, au ramasse-miettes, sur un fichier déjà fermé).
        with suppress(Exception):
            if not sheet.closed:
                sheet.close()
        workbook.close()
