"""Classeurs ``.xlsx`` des états comptables (I3) : reprend les valeurs du serveur, aucun calcul."""

from __future__ import annotations

from typing import Any

from vorpal.plateforme.exports.xlsx import Column, build_workbook

NOTICE = "Points A_VALIDER par un expert-comptable : ne vaut pas liasse officielle."
_AMOUNTS = (
    ("opening_debit", "Ouverture débit"),
    ("opening_credit", "Ouverture crédit"),
    ("period_debit", "Mouvement débit"),
    ("period_credit", "Mouvement crédit"),
    ("closing_debit", "Clôture débit"),
    ("closing_credit", "Clôture crédit"),
)


def _text(*headers: str) -> list[Column]:
    return [Column(h, "text") for h in headers]


def _amounts(*headers: str) -> list[Column]:
    return [Column(h, "amount") for h in headers]


def _book(columns: list[Column], rows: list[list[Any]], title: str) -> bytes:
    note: list[Any] = [None] * len(columns)
    note[next(i for i, c in enumerate(columns) if c.kind == "text")] = NOTICE
    return build_workbook(columns, [*rows, note], sheet_title=title)


def trial_balance(data: dict[str, Any]) -> bytes:
    columns = _text("Compte", "Libellé") + _amounts(*(h for _, h in _AMOUNTS))
    rows = [[r["code"], r["name"], *(r[k] for k, _ in _AMOUNTS)] for r in data["rows"]]
    rows.append(["", f"TOTAL ({data['currency']})", *(data["totals"][k] for k, _ in _AMOUNTS)])
    return _book(columns, rows, "Balance")


def general_ledger(data: dict[str, Any]) -> bytes:
    columns = [
        *_text("Compte"),
        Column("Date", "date"),
        *_text("Numéro", "Journal", "Libellé"),
        *_amounts("Débit", "Crédit", "Solde"),
    ]
    rows: list[list[Any]] = []
    for a in data["accounts"]:
        rows.append([a["code"], None, "", "", "Solde d'ouverture", None, None, a["opening_balance"]])
        rows.extend(
            [a["code"], ln["entry_date"], ln["number"], ln["journal_code"], ln["label"],
             ln["debit"], ln["credit"], ln["balance"]]
            for ln in a["lines"]
        )
    return _book(columns, rows, "Grand livre")


def statement(data: dict[str, Any]) -> bytes:
    columns = _text("Code", "Rubrique") + _amounts(f"Montant ({data['currency']})")
    rows = [[ln["code"], ln["label"], ln["value"]] for ln in data["lines"]]
    return _book(columns, rows, "Bilan" if data["code"] == "bilan" else "Compte de résultat")


def journal(entries: list[dict[str, Any]]) -> bytes:
    columns = [
        Column("Date", "date"),
        *_text("Numéro", "Journal", "Compte", "Libellé", "Devise"),
        *_amounts("Débit (devise d'origine)", "Crédit (devise d'origine)", "Débit", "Crédit"),
    ]
    rows = [
        [e["entry_date"], e["number"], e["journal_code"], ln["account_code"], ln["label"] or e["label"],
         e["currency"], ln["tx_debit"], ln["tx_credit"], ln["debit"], ln["credit"]]
        for e in entries
        for ln in e["lines"]
    ]
    return _book(columns, rows, "Journal")
