"""Contrôle d'un classeur AVANT openpyxl (L-5) : l'archive, puis chacune de ses parties XML.

openpyxl charge les chaînes partagées et chaque élément ``<row>`` en mémoire : les bombes (décompression,
entités, ligne géante) doivent donc être refusées avant lui. Les parties XML sont lues en flux par ``expat`` :
toute déclaration de type de document est refusée. La partie VBA n'est jamais interprétée ni conservée.
"""

from __future__ import annotations

import io
import time
import zipfile
from dataclasses import dataclass
from typing import IO, Any
from xml.parsers import expat

from vorpal.plateforme.imports.errors import ImportRefused
from vorpal.plateforme.imports.limits import Limits

_CHUNK = 64 * 1024
_BOMS = (b"\xef\xbb\xbf", b"\xff\xfe", b"\xfe\xff", b"\x00<")  # marques d'ordre et UTF-16 sans marque
_XML_SUFFIXES = (".xml", ".rels", ".vml")


@dataclass
class ArchiveReport:
    has_macros: bool = False
    formulas_without_value: bool = False


def _rejected(detail: str) -> ImportRefused:
    return ImportRefused("archive_rejected", detail)


def _unreadable() -> ImportRefused:
    return ImportRefused("file_unreadable", "Le classeur est illisible ou endommagé.")


def check_deadline(deadline: float) -> None:
    if time.monotonic() > deadline:
        raise ImportRefused("analysis_timeout", "L'analyse du fichier est trop longue : fichier refusé.")


def _check_entries(entries: list[zipfile.ZipInfo], limits: Limits) -> None:
    if len(entries) > limits.max_zip_entries:
        raise _rejected("L'archive contient trop d'entrées.")
    seen: set[str] = set()
    total = 0
    for info in entries:
        name = info.filename
        if (
            name.startswith("/")
            or "\\" in name
            or ":" in name
            or "\x00" in info.orig_filename
            or ".." in name.split("/")
        ):
            raise _rejected("L'archive contient un chemin interdit.")
        if name.lower() in seen:
            raise _rejected("L'archive contient deux entrées de même nom.")
        seen.add(name.lower())
        if info.flag_bits & 0x1:
            raise ImportRefused("unsupported_file_type", "Les fichiers chiffrés sont refusés.", 415)
        if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
            raise _rejected("L'archive emploie une compression non prise en charge.")
        if info.file_size > limits.max_entry_bytes:
            raise _rejected("Une partie de l'archive est trop volumineuse.")
        if (
            info.file_size > limits.ratio_floor_bytes
            and info.file_size > limits.max_ratio * max(info.compress_size, 1)
        ):
            raise _rejected("L'archive est anormalement compressée.")
        total += info.file_size
    if total > limits.max_unzipped_bytes:
        raise _rejected("Le contenu décompressé de l'archive est trop volumineux.")


def _check_is_workbook(names: set[str]) -> None:
    if "[Content_Types].xml" not in names or "xl/workbook.xml" not in names:
        raise ImportRefused("unsupported_file_type", "Ce n'est pas un classeur Excel.", 415)


class _XmlScan:
    """Lit une partie XML sans construire d'arbre : bornes de structure et formules sans valeur."""

    def __init__(self, limits: Limits, report: ArchiveReport) -> None:
        self.limits = limits
        self.report = report
        self.depth = 0
        self.row_elements = 0
        self.text = 0
        self.strings = 0
        self.formula = False
        self.text_result = False
        self.value = False
        self.in_value = False
        parser = expat.ParserCreate()
        parser.StartDoctypeDeclHandler = self._doctype
        parser.StartElementHandler = self._start
        parser.EndElementHandler = self._end
        parser.CharacterDataHandler = self._data
        self.parser = parser

    def _doctype(self, *_: Any) -> None:
        raise _rejected("Le classeur contient une définition de type XML (entités), interdite.")

    def _start(self, tag: str, _attributes: dict[str, str]) -> None:
        name = tag.rpartition(":")[2]
        self.depth += 1
        self.row_elements += 1
        self.text = 0
        if self.depth > self.limits.max_xml_depth:
            raise _rejected("Le classeur contient un XML trop imbriqué.")
        if name in ("row", "si", "sheetData"):
            self.row_elements = 0
        elif self.row_elements > self.limits.max_row_elements:
            raise _rejected("Le classeur contient une structure XML démesurée.")
        if name == "si":
            self.strings += 1
            if self.strings > self.limits.max_shared_strings:
                raise _rejected("Le classeur contient trop de textes partagés.")
        if name == "c":
            # t="str" : un résultat texte enregistré peut légitimement être vide.
            self.formula = False
            self.value = False
            self.text_result = _attributes.get("t") == "str"
        elif name == "f":
            self.formula = True
        elif name == "v":
            self.in_value = True
            self.value = self.value or self.text_result
        elif name == "is":
            self.value = True

    def _end(self, tag: str) -> None:
        self.depth -= 1
        self.text = 0
        self.in_value = False
        if tag.rpartition(":")[2] == "c" and self.formula and not self.value:
            self.report.formulas_without_value = True

    def _data(self, data: str) -> None:
        self.text += len(data)
        if self.in_value:
            self.value = True
        if self.text > self.limits.max_xml_text:
            raise _rejected("Le classeur contient un texte XML démesuré.")


def _scan_part(stream: IO[bytes], name: str, scan: _XmlScan, deadline: float) -> None:
    head = stream.read(_CHUNK)
    text = head.lstrip()
    looks_like_xml = text.startswith((b"<", *_BOMS))
    if not looks_like_xml:
        # openpyxl suit les relations, pas les extensions : tout ce qui ressemble à du XML est contrôlé.
        if name.endswith(_XML_SUFFIXES) or (head and not text):
            raise _unreadable()
        return
    chunk = head
    while chunk:
        check_deadline(deadline)
        scan.parser.Parse(chunk, False)
        chunk = stream.read(_CHUNK)
    scan.parser.Parse(b"", True)


def inspect_archive(data: bytes, limits: Limits, deadline: float) -> ArchiveReport:
    """Contrôle l'archive entière ; lève ``ImportRefused`` au moindre doute."""
    report = ArchiveReport()
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            entries = archive.infolist()
            _check_entries(entries, limits)
            names = {info.filename for info in entries}
            _check_is_workbook(names)
            report.has_macros = any(
                n.lower().rsplit("/", 1)[-1] == "vbaproject.bin" or n.lower().startswith("xl/macrosheets/")
                for n in names
            ) or b"macroenabled" in archive.read("[Content_Types].xml").lower()
            for info in entries:
                check_deadline(deadline)
                with archive.open(info) as stream:
                    _scan_part(stream, info.filename.lower(), _XmlScan(limits, report), deadline)
    except ImportRefused:
        raise
    except Exception as exc:  # archive tronquée, CRC faux, XML mal formé, encodage inconnu...
        raise _unreadable() from exc
    return report
