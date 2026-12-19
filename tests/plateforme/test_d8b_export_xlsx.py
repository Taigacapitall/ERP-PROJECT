"""D8 lot B : export ``.xlsx`` des factures.

Deux étages. Le FABRICANT (``vorpal.plateforme.exports``) est testé seul : types de cellules, aucune formule
(vecteurs de la fiche ET vecteurs partagés ``docs/contrats/neutralisation_formules.json``, sans copie locale),
précision des montants, plafond, extra absent. La ROUTE (``GET /invoices/export.xlsx``) est testée avec de
vraies sessions et le vrai module Ventes : parité cellule par cellule avec ``export.csv`` pour chaque filtre,
droits, isolation entre entreprises, plafond, en-têtes. L'ouverture dans Excel n'est PAS testée ici.
"""

from __future__ import annotations

import csv
import io
import json
import re
import subprocess
import sys
import zipfile
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI

from tests.plateforme import api_world as aw
from tests.plateforme.api_helpers import assert_problem
from tests.plateforme.api_world import (
    ADMIN_A,
    ADMIN_B,
    NOBODY_A,
    READER_A,
    World,
    build_app,
    login_ok,
    new_client,
)
from tests.plateforme.d3_world import activate_sales
from tests.plateforme.test_api_ventes import (
    FORMULA_NAME,
    Session,
    issued_invoice,
    make_customer,
    ventes_rows,
)
from vorpal.modules.ventes.services.documents import neutralize_cell
from vorpal.plateforme.api.modules import ventes as ventes_routes
from vorpal.plateforme.api.modules.ventes import router as ventes_router
from vorpal.plateforme.exports import invoices as invoices_export
from vorpal.plateforme.exports import xlsx as xlsx_export
from vorpal.plateforme.exports.xlsx import (
    Column,
    XlsxFormatError,
    XlsxTooLargeError,
    XlsxUnavailableError,
    amount_fits_a_number,
    build_workbook,
)

box = aw.box
strategy = aw.strategy
world = aw.world

ROOT = Path(__file__).resolve().parents[2]
VECTORS = json.loads((ROOT / "docs" / "contrats" / "neutralisation_formules.json").read_text(encoding="utf-8"))
#: Vecteurs de la fiche D8 (test 9) : relus comme TEXTE, jamais comme formule.
DANGEROUS = ["=1+1", "+1", "-2+3", "@SUM(A1)", "\tx", " =1+1", '=HYPERLINK("http://x")', "\rx", "a\nb"]
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
FORMULA_TAG = re.compile(r"<f[\s>/]")


# ---------------------------------------------------------------------------------------- outils
def load(content: bytes) -> Any:
    from openpyxl import load_workbook

    return load_workbook(io.BytesIO(content)).active


def sheet_xml(content: bytes) -> str:
    return zipfile.ZipFile(io.BytesIO(content)).read("xl/worksheets/sheet1.xml").decode("utf-8")


def normalised(value: str) -> str:
    """Ce que le fabricant fait d'un texte : CR/CRLF -> LF (le XML ne garde pas un CR littéral)."""
    return value.replace("\r\n", "\n").replace("\r", "\n")


def assert_inert(content: bytes) -> None:
    """Le fichier ne contient ni formule, ni macro, ni lien externe."""
    archive = zipfile.ZipFile(io.BytesIO(content))
    assert not FORMULA_TAG.search(sheet_xml(content)), "balise <f> trouvée : une cellule est une formule"
    names = archive.namelist()
    assert not [n for n in names if "vba" in n.lower() or "externalLink" in n or n.endswith(".bin")], names
    for name in names:
        if name.endswith(".rels"):
            assert "TargetMode=\"External\"" not in archive.read(name).decode("utf-8"), name


TEXT = Column("t", "text")
AMOUNT = Column("m", "amount")
DATE = Column("d", "date")
INT = Column("n", "integer")


# ================================================================ fabricant : types de cellules
def test_headers_and_cell_types() -> None:
    content = build_workbook(
        [TEXT, DATE, AMOUNT, INT],
        [["Dupont", date(2026, 11, 24), Decimal("1240.00"), 7], ["Seul", None, None, None]],
        sheet_title="Essai",
    )
    sheet = load(content)
    assert sheet.title == "Essai"
    rows = list(sheet.iter_rows())
    assert [c.value for c in rows[0]] == ["t", "d", "m", "n"]
    text, day, amount, count = rows[1]
    assert (text.value, text.data_type) == ("Dupont", "s")
    assert day.data_type == "d" and day.value == datetime(2026, 11, 24)
    assert amount.data_type == "n" and amount.value == 1240 and amount.number_format == "#,##0.00"
    assert count.data_type == "n" and count.value == 7
    assert rows[2][0].value == "Seul" and all(c.value is None for c in rows[2][1:])  # vides : rien d'écrit
    assert_inert(content)


def test_the_workbook_is_written_in_write_only_mode_with_one_sheet() -> None:
    content = build_workbook([TEXT], [["a"]])
    names = zipfile.ZipFile(io.BytesIO(content)).namelist()
    assert [n for n in names if n.startswith("xl/worksheets/")] == ["xl/worksheets/sheet1.xml"]
    assert "xl/sharedStrings.xml" not in names  # écriture seule : chaînes en ligne


# ================================================================ fabricant : aucune formule
@pytest.mark.parametrize("value", DANGEROUS)
def test_dangerous_text_is_read_back_as_text_without_formula_tag(value: str) -> None:
    content = build_workbook([TEXT], [[value]])
    cell = load(content)["A2"]
    assert cell.value == normalised(value) and cell.data_type == "s"
    assert_inert(content)


def test_text_is_sanitised_not_refused() -> None:
    content = build_workbook([TEXT], [["a\x00b\x1fc"], ["ligne1\r\nligne2\rligne3"]])
    sheet = load(content)
    assert sheet["A2"].value == "abc"  # caractères interdits retirés (openpyxl refuserait la cellule)
    assert sheet["A3"].value == "ligne1\nligne2\nligne3"
    assert_inert(content)


def test_shared_vectors_are_the_same_on_both_sides() -> None:
    texts = [v for v in VECTORS if v["nature"] == "texte"]
    assert texts, "vecteurs partagés introuvables"
    for vector in texts:
        assert neutralize_cell(vector["entree"]) == vector["attendu"], vector  # règle du serveur (module)
    # Le fabricant écrit en texte aussi bien l'entrée brute que la valeur déjà neutralisée.
    values = [v for pair in texts for v in (pair["entree"], pair["attendu"]) if v != ""]
    content = build_workbook([TEXT], [[v] for v in values])
    sheet = load(content)
    for index, expected in enumerate(values, start=2):
        cell = sheet.cell(row=index, column=1)
        assert (cell.value, cell.data_type) == (normalised(expected), "s"), expected
    assert_inert(content)


# ================================================================ fabricant : précision des montants
@pytest.mark.parametrize(
    ("raw", "as_number"),
    [
        ("0.1", True),
        ("1240.00", True),
        ("3850000.00", True),
        ("-0.01", True),
        ("-1234567.50", True),
        ("123456789012345", True),  # 15 chiffres significatifs
        ("1234567890123.45", True),
        ("1234567890123456", False),  # 16
        ("0.1234567890123456", False),
        ("12345678901234567890.12", False),
    ],
)
def test_amount_is_a_number_only_when_it_is_exact(raw: str, as_number: bool) -> None:
    value = Decimal(raw)
    assert amount_fits_a_number(value) is as_number
    cell = load(build_workbook([AMOUNT], [[value]]))["A2"]
    if as_number:
        assert cell.data_type == "n" and Decimal(repr(cell.value)) == value
    else:
        assert cell.data_type == "s" and cell.value == raw  # texte EXACT, aucune perte
        assert Decimal(cell.value) == value


def test_shared_amount_vectors_survive_as_numbers() -> None:
    canonical = [v["entree"] for v in VECTORS if v["nature"] == "montant" and "," not in v["entree"]]
    assert canonical
    sheet = load(build_workbook([AMOUNT], [[Decimal(v)] for v in canonical]))
    for index, raw in enumerate(canonical, start=2):
        assert Decimal(repr(sheet.cell(row=index, column=1).value)) == Decimal(raw), raw


@pytest.mark.filterwarnings("error::pytest.PytestUnraisableExceptionWarning")
def test_non_finite_amounts_are_refused() -> None:
    for bad in (Decimal("NaN"), Decimal("Infinity")):
        assert amount_fits_a_number(bad) is False
        with pytest.raises(XlsxFormatError):
            build_workbook([AMOUNT], [[bad]])


# ================================================================ fabricant : plafond, erreurs, extra absent
@pytest.mark.filterwarnings("error::pytest.PytestUnraisableExceptionWarning")
def test_row_cap_counts_data_rows_and_produces_nothing_above_it() -> None:
    assert build_workbook([TEXT], [["a"], ["b"]], max_rows=2)
    with pytest.raises(XlsxTooLargeError) as raised:
        build_workbook([TEXT], ([str(i)] for i in range(3)), max_rows=2)
    assert raised.value.max_rows == 2 and "2" in str(raised.value)


@pytest.mark.filterwarnings("error::pytest.PytestUnraisableExceptionWarning")
def test_values_must_match_their_column() -> None:
    with pytest.raises(XlsxFormatError):
        build_workbook([AMOUNT], [["12.50"]])  # une chaîne dans une colonne montant
    with pytest.raises(XlsxFormatError):
        build_workbook([INT], [[True]])
    with pytest.raises(XlsxFormatError):
        build_workbook([TEXT, TEXT], [["a"]])  # mauvais nombre de cellules


def test_missing_extra_is_reported_not_crashed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "openpyxl", None)
    assert xlsx_export.is_available() is False
    with pytest.raises(XlsxUnavailableError):
        build_workbook([TEXT], [["a"]])


def test_importing_the_api_does_not_import_openpyxl() -> None:
    code = (
        "import sys, vorpal.plateforme.api.modules.ventes, vorpal.plateforme.exports.invoices;"
        "assert 'openpyxl' not in sys.modules, 'openpyxl importé au démarrage'"
    )
    done = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, check=False)
    assert done.returncode == 0, done.stderr


# ================================================================ adaptateur CSV -> lignes typées
def _csv(rows: list[list[str]]) -> str:
    out = io.StringIO()
    writer = csv.writer(out, delimiter=";", lineterminator="\n")
    writer.writerow([c.header for c in invoices_export.INVOICE_COLUMNS])
    writer.writerows(rows)
    return out.getvalue()


def _invoice_row(**over: str) -> list[str]:
    base = {
        "numero": "FA-1", "type": "vente", "statut": "Payée", "client": "Dupont", "date": "2026-11-24",
        "echeance": "2026-12-24", "devise": "USD", "ht": "100.00", "tva": "16.00", "ttc": "116.00",
        "avoirs": "0.00", "paye": "116.00", "net": "0.00", "retard": "0",
    }  # fmt: skip
    base.update(over)
    return list(base.values())


def test_csv_adapter_types_every_column_and_keeps_embedded_separators() -> None:
    awkward = "Société; \"Kasaï\"\nNégoce"
    rows = list(invoices_export.rows_from_csv(_csv([_invoice_row(client=awkward, ht="", tva="")])))
    assert rows[0][3] == awkward
    assert rows[0][4] == date(2026, 11, 24) and rows[0][5] == date(2026, 12, 24)
    assert rows[0][7] is None and rows[0][8] is None  # total_ht / total_tva vides : cellules vides
    assert rows[0][9] == Decimal("116.00") and rows[0][13] == 0


@pytest.mark.parametrize("bad", [_invoice_row(ttc="12,50"), _invoice_row(date="24/11/2026"), _invoice_row(retard="x")])
def test_csv_adapter_refuses_malformed_values(bad: list[str]) -> None:
    with pytest.raises(XlsxFormatError):
        list(invoices_export.rows_from_csv(_csv([bad])))


def test_csv_adapter_refuses_a_drifted_header() -> None:
    with pytest.raises(XlsxFormatError):
        list(invoices_export.rows_from_csv("numero;type\nFA-1;vente\n"))


# ================================================================ route : fixtures
@pytest.fixture
def app(world: World) -> FastAPI:
    activate_sales(world)
    return build_app(world, ventes_router)


@pytest.fixture
def admin(app: FastAPI) -> Session:
    return Session(app, ADMIN_A)


@pytest.fixture
def beta(app: FastAPI) -> Session:
    return Session(app, ADMIN_B)


@pytest.fixture
def filled(admin: Session) -> dict[str, str]:
    """Trois factures émises chez deux clients, dont un client au nom piégé."""
    alpha = make_customer(admin, "Dupont")
    evil = make_customer(admin, FORMULA_NAME)
    issued_invoice(admin, alpha["id"], "100.00")
    issued_invoice(admin, alpha["id"], "250.50")
    issued_invoice(admin, evil["id"], "50.00")
    return {"alpha": alpha["id"], "evil": evil["id"]}


def csv_rows(admin: Session, **params: Any) -> list[list[str]]:
    r = admin.get("/invoices/export.csv", params=params)
    assert r.status_code == 200, r.text
    return list(csv.reader(io.StringIO(r.text, newline=""), delimiter=";"))


def xlsx_rows(admin: Session, **params: Any) -> list[list[Any]]:
    r = admin.get("/invoices/export.xlsx", params=params)
    assert r.status_code == 200, r.text
    assert_inert(r.content)
    return [[c.value for c in row] for row in load(r.content).iter_rows()]


def assert_same_as_csv(csv_data: list[list[str]], xlsx_data: list[list[Any]]) -> None:
    assert len(csv_data) == len(xlsx_data)
    assert csv_data[0] == xlsx_data[0]  # mêmes 14 en-têtes
    for csv_row, xlsx_row in zip(csv_data[1:], xlsx_data[1:], strict=True):
        assert len(xlsx_row) == 14
        for index, (raw, cell) in enumerate(zip(csv_row, xlsx_row, strict=True)):
            kind = invoices_export.INVOICE_COLUMNS[index].kind
            if raw == "":
                assert cell is None, (index, cell)
            elif kind == "date":
                assert cell.date().isoformat() == raw
            elif kind == "amount":
                value = cell if isinstance(cell, str) else Decimal(repr(cell))
                assert Decimal(value) == Decimal(raw), (index, raw, cell)
            elif kind == "integer":
                assert cell == int(raw)
            else:
                assert cell == raw


# ================================================================ route : contenu et parité
def test_xlsx_export_has_the_documented_shape(admin: Session, filled: dict[str, str]) -> None:
    r = admin.get("/invoices/export.xlsx")
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == XLSX
    assert 'filename="factures.xlsx"' in r.headers["content-disposition"]
    sheet = load(r.content)
    assert sheet.title == "Factures" and sheet.max_column == 14 and sheet.max_row == 4
    first = next(sheet.iter_rows(min_row=2, max_row=2))
    kinds = [c.data_type for c in first]
    assert kinds[:4] == ["s", "s", "s", "s"] and kinds[4:6] == ["d", "d"] and kinds[6] == "s"
    assert set(kinds[7:]) == {"n"}


def test_response_headers_match_the_csv_ones(admin: Session, filled: dict[str, str]) -> None:
    csv_response = admin.get("/invoices/export.csv")
    xlsx_response = admin.get("/invoices/export.xlsx")
    for name in ("cache-control", "x-content-type-options", "content-security-policy"):
        assert xlsx_response.headers.get(name) == csv_response.headers.get(name), name
    assert xlsx_response.headers["cache-control"] == "no-store"


def test_xlsx_equals_csv_cell_by_cell(admin: Session, filled: dict[str, str]) -> None:
    assert_same_as_csv(csv_rows(admin), xlsx_rows(admin))


def test_formula_like_customer_name_stays_text_and_is_neutralised_like_the_csv(
    admin: Session, filled: dict[str, str]
) -> None:
    rows = xlsx_rows(admin)
    clients = {row[3] for row in rows[1:]}
    assert "'" + FORMULA_NAME in clients and "Dupont" in clients
    for row in rows[1:]:
        for cell in (*row[:4], row[6]):
            assert not str(cell).startswith(("=", "+", "-", "@"))


def test_each_filter_gives_the_same_subset_as_the_csv(admin: Session, filled: dict[str, str]) -> None:
    cases: list[dict[str, Any]] = [
        {},
        {"customer_id": filled["alpha"]},
        {"customer_id": filled["evil"]},
        {"invoice_type": "vente"},
        {"invoice_type": "avoir"},
        {"unpaid_only": "true"},
        {"status": "DRAFT"},
        {"status": "CERTIFIED"},
        {"date_from": "2999-01-01"},
        {"date_to": "2000-01-01"},
        {"date_from": "2000-01-01", "date_to": "2999-12-31"},
        {"as_of": "2030-01-01", "unpaid_only": "true"},
    ]
    sizes = set()
    for params in cases:
        expected = csv_rows(admin, **params)
        sizes.add(len(expected))
        assert_same_as_csv(expected, xlsx_rows(admin, **params))
    assert len(sizes) > 2, "les filtres doivent réellement produire des sous-ensembles différents"


@pytest.mark.parametrize(
    "params", [{"status": "N_IMPORTE_QUOI"}, {"invoice_type": "autre"}, {"date_from": "pas-une-date"}]
)
def test_bad_filters_are_refused_like_the_csv(admin: Session, params: dict[str, str]) -> None:
    csv_response = admin.get("/invoices/export.csv", params=params)
    xlsx_response = admin.get("/invoices/export.xlsx", params=params)
    assert xlsx_response.status_code == csv_response.status_code == 422
    assert xlsx_response.json()["code"] == csv_response.json()["code"]


# ================================================================ route : droits et isolation
def test_the_route_is_in_the_isolation_and_permission_matrices(app: FastAPI) -> None:
    rows = [r for r in ventes_rows(app) if r.path.endswith("/invoices/export.xlsx")]
    assert len(rows) == 1 and rows[0].permissions == ("ventes.view",)  # la matrice la balaie sans modification


def test_anonymous_nobody_and_reader(app: FastAPI) -> None:
    assert_problem(new_client(app).get("/api/v1/invoices/export.xlsx"), 401, "session_required")
    client = new_client(app)
    login_ok(client, NOBODY_A)
    assert_problem(client.get("/api/v1/invoices/export.xlsx"), 403, "permission_denied")
    reader = new_client(app)
    login_ok(reader, READER_A)
    assert reader.get("/api/v1/invoices/export.xlsx").status_code == 200


def test_a_company_never_sees_the_invoices_of_another(
    admin: Session, beta: Session, filled: dict[str, str]
) -> None:
    secret = make_customer(beta, "SECRET-BETA")
    issued_invoice(beta, secret["id"], "999.00")
    a_clients = {row[3] for row in xlsx_rows(admin)[1:]}
    b_rows = xlsx_rows(beta)
    assert "SECRET-BETA" not in a_clients
    assert [row[3] for row in b_rows[1:]] == ["SECRET-BETA"]
    assert "Dupont" not in {row[3] for row in b_rows[1:]}


# ================================================================ route : plafond et extra absent
def test_ventes_cap_still_applies_exactly_as_for_the_csv(
    admin: Session, filled: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    import vorpal.modules.ventes.api_facade as facade

    monkeypatch.setattr(facade, "EXPORT_MAX_ROWS", 1)
    assert_problem(admin.get("/invoices/export.csv"), 422, "sales_validation_error")
    assert_problem(admin.get("/invoices/export.xlsx"), 422, "sales_validation_error")


def test_platform_cap_answers_a_stable_problem(
    admin: Session, filled: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    real = ventes_routes.invoices_workbook
    monkeypatch.setattr(ventes_routes, "invoices_workbook", lambda text: real(text, max_rows=1))
    problem = assert_problem(admin.get("/invoices/export.xlsx"), 422, "xlsx_too_large")
    assert "1" in problem["detail"]
    assert admin.get("/invoices/export.csv").status_code == 200  # le CSV n'est pas concerné


def test_missing_extra_answers_503_with_a_stable_code(
    admin: Session, filled: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(xlsx_export, "is_available", lambda: False)
    assert_problem(admin.get("/invoices/export.xlsx"), 503, "xlsx_unavailable")
    assert admin.get("/invoices/export.csv").status_code == 200  # le reste de l'API fonctionne


def test_extra_vanishing_during_the_build_also_answers_503(
    admin: Session, filled: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(xlsx_export, "is_available", lambda: True)
    monkeypatch.setitem(sys.modules, "openpyxl", None)
    assert_problem(admin.get("/invoices/export.xlsx"), 503, "xlsx_unavailable")
