"""Brique H1 : lecture sécurisée. Aucun fichier dangereux accepté (sans PostgreSQL)."""

from __future__ import annotations

import io
import tempfile
import tracemalloc
import zipfile
from dataclasses import replace
from datetime import date, datetime
from typing import Any

import pytest

from tests.plateforme import h1_files as h
from vorpal.plateforme.imports.errors import ImportRefused
from vorpal.plateforme.imports.limits import DEFAULT_LIMITS
from vorpal.plateforme.imports.readers import Document, read_file


def refused(data: bytes, name: str, code: str, **kw: Any) -> None:
    with pytest.raises(ImportRefused) as caught:
        read_file(data, name, **kw)
    assert caught.value.code == code, caught.value.detail


def codes(document: Document) -> list[str]:
    return [w.code for w in document.warnings]


# -- CSV ------------------------------------------------------------------------------------------
@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "cp1252"])
def test_encodings(encoding: str) -> None:
    sheet = read_file("nom;ville\nÉlodie;Liège €\n".encode(encoding), "a.csv").sheets[0]
    assert sheet.headers == ("nom", "ville")
    assert sheet.rows == (("Élodie", "Liège €"),)


@pytest.mark.parametrize("sep", [";", ",", "\t"])
def test_separators(sep: str) -> None:
    sheet = read_file(f"a{sep}b\n1{sep}2\n".encode(), "a.csv").sheets[0]
    assert sheet.rows == (("1", "2"),)


def test_decimal_comma_is_kept_as_is() -> None:
    assert read_file(b"nom;montant\nx;1234,50\n", "a.csv").sheets[0].rows == (("x", "1234,50"),)
    single = read_file(b"montant\n1,50\n2,75\n", "a.csv").sheets[0]
    assert single.rows == (("1,50",), ("2,75",))


def test_formulas_are_not_neutralised_on_reading() -> None:
    assert read_file(b"a;b\n=1+1;@x\n", "a.csv").sheets[0].rows == (("=1+1", "@x"),)


def test_blank_and_ragged_lines() -> None:
    sheet = read_file(b"a;b\n\n1\n;;\n\n", "a.csv").sheets[0]
    assert sheet.rows == (("", ""), ("1", "")) and sheet.row_count == 2


def test_ambiguous_separator_is_refused() -> None:
    refused(b"a;b,c\n1;2,3\n", "a.csv", "ambiguous_separator")


@pytest.mark.parametrize(
    "data", [b"", b'a;b\n"1;2\n', b"a;b\n\x00;1\n", "a;b\n1;2\n".encode("utf-16"), b"a;b\n\x81;1\n"]
)
def test_malformed_csv(data: bytes) -> None:
    refused(data, "a.csv", "file_unreadable")


# -- types ------------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("data", "name"),
    [
        (b"a;b\n", "a.txt"),
        (b"a;b\n", "sans_extension"),
        (b"a;b\n", "faux.xlsx"),
        (h.xlsx(["a"]), "classeur.csv"),
        (h.xlsx(["a"]), "classeur.xls"),
        (b"\xd0\xcf\x11\xe0\xa1\xb1", "ancien.xls"),
        (b"\xd0\xcf\x11\xe0\xa1\xb1", "chiffre.xlsx"),
    ],
)
def test_unsupported_types(data: bytes, name: str) -> None:
    refused(data, name, "unsupported_file_type")


def test_a_zip_that_is_not_a_workbook_is_refused() -> None:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        archive.writestr("lettre.txt", "x")
    refused(out.getvalue(), "a.xlsx", "unsupported_file_type")


# -- classeurs sains -----------------------------------------------------------------------------
def test_values_become_exact_text() -> None:
    data = h.xlsx(
        ["n", "petit", "grand", "d", "dt", "b"],
        [1.5, 1e-7, 1e20, date(2026, 1, 31), datetime(2026, 1, 31, 8, 30), True],
    )
    document = read_file(data, "a.xlsx")
    assert document.sheets[0].rows[0] == (
        "1.5", "0.0000001", "100000000000000000000", "2026-01-31", "2026-01-31T08:30:00", "TRUE",
    )
    assert codes(document) == []


def test_more_than_15_significant_digits_is_flagged() -> None:
    data = h.with_sheet('<row r="1"><c r="A1"><v>0</v></c></row><row r="2"><c r="A2"><v>1234567890123456789</v></c></row>')
    document = read_file(data, "a.xlsx")
    assert document.sheets[0].rows[0] == ("1234567890123456789",)
    assert codes(document) == ["precision_risk"]


def test_formula_without_saved_value_gives_an_empty_cell_and_a_warning() -> None:
    document = read_file(h.xlsx(["a", "b"], [1, "=A2*2"]), "a.xlsx")
    assert document.sheets[0].rows[0] == ("1", "")
    assert codes(document) == ["formulas_without_value"]


def test_saved_value_of_a_formula_is_read_and_not_recomputed() -> None:
    data = h.with_sheet('<row r="1"><c r="A1"><v>1</v></c></row><row r="2"><c r="A2"><f>1+1</f><v>7</v></c></row>')
    document = read_file(data, "a.xlsx")
    assert document.sheets[0].rows == (("7",),) and codes(document) == []


def test_xlsm_macro_is_reported_and_nothing_of_it_is_returned() -> None:
    marker = b"MACRO-SECRETE-Shell"
    data = h.rezip(h.xlsx(["a"], ["1"]), add={"xl/vbaProject.bin": marker})
    document = read_file(data, "a.xlsm")
    assert document.format == "xlsm" and codes(document) == ["macros_ignored"]
    assert marker.decode() not in repr(document)
    refused(data, "a.xlsx", "unsupported_file_type")


def test_lying_dimensions_do_not_hide_rows() -> None:
    body = '<row r="1"><c r="A1"><v>1</v></c></row><row r="2"><c r="A2"><v>2</v></c></row>'
    xml = h.sheet_xml(body).replace(b"<sheetData>", b'<dimension ref="A1"/><sheetData>')
    assert read_file(h.rezip(h.xlsx(["a"]), {h.SHEET: xml}), "a.xlsx").sheets[0].row_count == 1


# -- fichiers piégés -----------------------------------------------------------------------------
def test_decompression_bomb() -> None:
    refused(h.rezip(h.xlsx(["a"]), add={"xl/media/x.bin": b"0" * 20_000_000}), "a.xlsx", "archive_rejected")


def test_total_unzipped_size_and_entry_count() -> None:
    small = replace(DEFAULT_LIMITS, max_unzipped_bytes=1000)
    refused(h.xlsx(["a"]), "a.xlsx", "archive_rejected", limits=small)
    refused(h.xlsx(["a"]), "a.xlsx", "archive_rejected", limits=replace(DEFAULT_LIMITS, max_zip_entries=2))


@pytest.mark.parametrize("name", ["../evil.xml", "xl/../../evil", "/etc/passwd", "a\\b", "c:x"])
def test_forbidden_paths(name: str) -> None:
    refused(h.rezip(h.xlsx(["a"]), add={name: b"x"}), "a.xlsx", "archive_rejected")


@pytest.mark.parametrize(
    "prologue",
    [
        '<!DOCTYPE w [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;&a;&a;">]>',
        '<!DOCTYPE w [<!ENTITY x SYSTEM "file:///etc/passwd">]>',
    ],
)
def test_xml_bomb_and_external_entity(prologue: str) -> None:
    refused(h.with_sheet("", prologue), "a.xlsx", "archive_rejected")


def test_xml_hidden_behind_another_extension_is_scanned_too() -> None:
    data = h.rezip(h.xlsx(["a"]), add={"xl/cache.bin": b'<!DOCTYPE a [<!ENTITY b "c">]><a/>'})
    refused(data, "a.xlsx", "archive_rejected")


def test_gigantic_row_is_refused_before_openpyxl() -> None:
    refused(h.with_sheet('<row r="1">' + "<c/>" * 60_000 + "</row>"), "a.xlsx", "archive_rejected")


@pytest.mark.parametrize("cut", [10, 200, -30])
def test_truncated_zip(cut: int) -> None:
    refused(h.xlsx(["a"])[:cut], "a.xlsx", "file_unreadable")


def test_broken_xml() -> None:
    refused(h.rezip(h.xlsx(["a"]), {h.SHEET: b"<worksheet><sheetData>"}), "a.xlsx", "file_unreadable")


def test_openpyxl_must_be_protected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("openpyxl.xml.DEFUSEDXML", False)
    refused(h.xlsx(["a"]), "a.xlsx", "service_unavailable")


# -- plafonds ------------------------------------------------------------------------------------
def csv_rows(count: int) -> bytes:
    return b"a;b\n" + b"1;2\n" * count


def test_row_limit_csv() -> None:
    assert read_file(csv_rows(50_000), "a.csv", keep_rows=20).sheets[0].row_count == 50_000
    refused(csv_rows(50_001), "a.csv", "too_many_rows")


def numbered(count: int) -> bytes:
    rows = (f'<row r="{n}"><c r="A{n}"><v>{n * 7919}</v></c></row>' for n in range(1, count + 1))
    return h.with_sheet("".join(rows))


def test_row_limit_xlsx() -> None:
    assert read_file(numbered(50_001), "a.xlsx", keep_rows=1).sheets[0].row_count == 50_000
    refused(numbered(50_002), "a.xlsx", "too_many_rows")
    refused(h.with_sheet('<row r="1048576"><c r="A1048576"><v>1</v></c></row>'), "a.xlsx", "too_many_rows")


def test_a_large_ordinary_workbook_is_accepted() -> None:
    """Le contrôle de compression ne doit pas refuser un vrai classeur répétitif."""
    data = h.xlsx(["date", "libellé", "montant", "devise"], *[["2026-01-01", "Vente", 100, "USD"]] * 50_000)
    assert read_file(data, "a.xlsx", keep_rows=20).sheets[0].row_count == 50_000


def test_file_size_limit() -> None:
    head = b"a\n"
    line = b"x" * 999 + b"\n"
    body = head + line * ((DEFAULT_LIMITS.max_file_bytes - len(head)) // len(line))
    exact = body + b"\n" * (DEFAULT_LIMITS.max_file_bytes - len(body))
    assert len(exact) == 10 * 1024 * 1024
    assert read_file(exact, "a.csv", keep_rows=1).sheets[0].row_count > 10_000
    refused(exact + b"\n", "a.csv", "file_too_large")


def test_columns_cells_and_time() -> None:
    refused((";".join("a" * 101)).encode(), "a.csv", "too_many_columns")
    refused(h.with_sheet('<row r="1"><c r="XFD1"><v>1</v></c></row>'), "a.xlsx", "too_many_columns")
    refused(b"a\n" + b"x" * 10_001, "a.csv", "cell_too_long")
    refused(h.xlsx(["a"]), "a.xlsx", "analysis_timeout", limits=replace(DEFAULT_LIMITS, max_seconds=-1.0))


def test_memory_stays_bounded_when_only_a_preview_is_kept() -> None:
    data = b"a;b;c\n" + b"123;456;789\n" * 50_000
    tracemalloc.start()
    try:
        read_file(data, "a.csv", keep_rows=20)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert peak < 20 * 1024 * 1024


def test_no_temporary_file_is_ever_created(monkeypatch: pytest.MonkeyPatch) -> None:
    def forbidden(*_: Any, **__: Any) -> Any:
        raise AssertionError("fichier temporaire créé")

    data = h.xlsx(["a"], ["1"])
    for name in ("mkstemp", "mkdtemp", "TemporaryFile", "NamedTemporaryFile", "SpooledTemporaryFile"):
        monkeypatch.setattr(tempfile, name, forbidden)
    read_file(data, "a.xlsx")


@pytest.mark.parametrize("encoding", ["utf-16", "utf-16-le", "utf-16-be"])
def test_utf16_entities_cannot_hide(encoding: str) -> None:
    xml = '<!DOCTYPE a [<!ENTITY b "c">]><a/>'.encode(encoding)
    refused(h.rezip(h.xlsx(["a"]), add={"xl/cache.bin": xml}), "a.xlsx", "archive_rejected")
