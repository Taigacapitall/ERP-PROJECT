"""Analyse des lignes d'un fichier d'import : PUR, sans base ni HTTP (brique H3, ADR-052).

Entrée : le modèle H2, la correspondance, les lignes lues par H1 et un instantané de l'existant fourni par le
module (dictionnaires simples : la Plateforme n'importe aucun module). Sortie : pour chaque ligne, l'action
prévue, les valeurs que H4 passera au service métier, les différences et des codes d'erreur stables.

Les règles reproduisent les services réels, y compris ce qu'ils NE savent PAS modifier :
- cellule vide : la valeur existante est conservée (les services traitent ``None`` comme « inchangé ») ;
- article : unité, devise et décimales sont figées après création ;
- fournisseur : les contacts ne sont pas modifiables ;
- client : changer le délai sans libellé recalcule « Net N jours » ; les contacts ne sont jamais supprimés.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Literal

from vorpal.plateforme.imports.mapping import normalize
from vorpal.plateforme.imports.templates import Field, Template

Mode = Literal["add_only", "update"]
Action = Literal["create", "update", "skip", "reject"]
Severity = Literal["error", "warning"]

CURRENCIES = ("USD", "CDF")
ERROR_MESSAGES: dict[str, str] = {
    "required": "Champ obligatoire vide.",
    "too_long": "Valeur trop longue.",
    "invalid_number": "Nombre invalide (exemples acceptés : 12 ou 12,5).",
    "invalid_integer": "Nombre entier, 0 ou plus, attendu.",
    "out_of_range": "Valeur hors des limites admises.",
    "too_many_decimals": "Trop de décimales pour cet article.",
    "invalid_currency": "Devise non prise en charge (USD ou CDF).",
    "formula_error": "La cellule contient une erreur de calcul.",
    "contact_name_required": "Le nom du contact est obligatoire si un champ contact est rempli.",
    "duplicate_in_file": "Plusieurs lignes du fichier désignent le même enregistrement.",
    "ambiguous_match": "Plusieurs enregistrements existants correspondent : précisez le code.",
    "code_deleted": "Ce code appartient à un enregistrement supprimé et reste réservé.",
}
WARNING_MESSAGES: dict[str, str] = {
    "already_exists": "Existe déjà : non modifié en mode « ajouter seulement ».",
    "unchanged": "Existe déjà et rien ne change.",
    "possible_duplicate": "Un enregistrement de même NIF ou de même nom existe : vérifiez.",
    "matched_by_nif": "Sans code : rapproché par le NIF.",
    "nif_repeated": "Ce NIF figure sur plusieurs lignes du fichier.",
    "invalid_email": "Adresse e-mail à vérifier.",
    "inactive_record": "L'enregistrement existant est désactivé.",
    "field_not_updatable": "Ce champ ne peut pas être modifié après la création : valeur ignorée.",
    "contact_not_updatable": "Les contacts d'un fournisseur ne sont pas modifiables : valeur ignorée.",
}
MESSAGES = {**ERROR_MESSAGES, **WARNING_MESSAGES}

_FORMULA_ERRORS = frozenset({"#REF!", "#DIV/0!", "#N/A", "#VALUE!", "#NAME?", "#NUM!", "#NULL!"})
_SPACES = "[ \u00a0\u202f]"
_DECIMAL = re.compile(rf"(?:\d{{1,3}}(?:{_SPACES}\d{{3}})+|\d+)(?:[.,]\d+)?")
_INTEGER = re.compile(r"[0-9]{1,9}")
_EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
_CONTACT = ("name", "email", "phone", "role")
_FROZEN_ARTICLE = ("unit", "currency", "quantity_decimals")


@dataclass
class Line:
    number: int
    key: str = ""
    label: str = ""
    action: Action = "reject"
    existing_id: str | None = None
    existing_version: int | None = None
    existing_fingerprint: str | None = None
    data: dict[str, Any] = field(default_factory=dict)
    differences: list[dict[str, Any]] = field(default_factory=list)
    problems: list[dict[str, str | None]] = field(default_factory=list)

    def add(self, code: str, column: str | None = None) -> None:
        severity: Severity = "error" if code in ERROR_MESSAGES else "warning"
        self.problems.append({"code": code, "field": column, "severity": severity})

    @property
    def failed(self) -> bool:
        return any(p["severity"] == "error" for p in self.problems)


@dataclass(frozen=True)
class Analysis:
    lines: list[Line]
    blank_lines: int


def fingerprint(record: Mapping[str, Any]) -> str:
    """Empreinte d'un enregistrement existant : H4 la recalcule pour détecter un changement (H3-6)."""
    text = json.dumps(record, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def parse_decimal(text: str) -> Decimal | None:
    """Virgule ou point décimal, espaces de milliers ; ``None`` au moindre doute (« 1.234,5 », signe, exposant)."""
    if not _DECIMAL.fullmatch(text):
        return None
    return Decimal(re.sub(_SPACES, "", text).replace(",", "."))


def _plain(value: Decimal) -> str:
    text = format(value, "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def _places(value: Decimal) -> int:
    text = _plain(value)
    return len(text.partition(".")[2])


class _Index:
    """Existant par code (supprimés compris), par NIF et par nom (vivants seulement)."""

    def __init__(self, records: Sequence[Mapping[str, Any]]) -> None:
        self.by_code: dict[str, Mapping[str, Any]] = {str(r["id"]): r for r in records}
        self.by_nif: dict[str, list[Mapping[str, Any]]] = {}
        self.by_name: dict[str, list[Mapping[str, Any]]] = {}
        for record in records:
            if record.get("deleted"):
                continue
            for index, key in ((self.by_nif, "nif"), (self.by_name, "name")):
                value = normalize(str(record["values"].get(key) or ""))
                if value:
                    index.setdefault(value, []).append(record)


class _Analyzer:
    def __init__(
        self,
        template: Template,
        mode: Mode,
        records: Sequence[Mapping[str, Any]],
        defaults: Mapping[str, str],
        limits: Mapping[str, int],
    ) -> None:
        self.template = template
        self.mode = mode
        self.index = _Index(records)
        self.defaults = defaults
        self.limits = limits
        self.partner = template.id in ("customers", "suppliers")
        self.fields: dict[str, Field] = {f.key: f for f in template.fields}

    # -- valeurs ----------------------------------------------------------------------------------
    def clean(self, line: Line, raw: Mapping[str, str]) -> dict[str, str]:
        """Valeurs non vides, contrôlées et mises sous forme canonique ; les valeurs fausses sont retirées."""
        values: dict[str, str] = {}
        for key, item in self.fields.items():
            text = raw.get(key, "").strip()
            if not text:
                if item.required:
                    line.add("required", key)
                continue
            if text.upper() in _FORMULA_ERRORS:
                line.add("formula_error", key)
                continue
            limit = self.limits.get(key)
            if limit is not None and len(text) > limit:
                line.add("too_long", key)
                continue
            if key in ("preferred_currency", "currency"):
                if text.upper() not in CURRENCIES:
                    line.add("invalid_currency", key)
                    continue
                text = text.upper()
            elif key in ("payment_terms_days", "quantity_decimals"):
                if not _INTEGER.fullmatch(text):
                    line.add("invalid_integer", key)
                    continue
                number = int(text)
                if key == "quantity_decimals" and number > self.limits["max_quantity_decimals"]:
                    line.add("out_of_range", key)
                    continue
                text = str(number)
            elif key == "reorder_threshold":
                amount = parse_decimal(text)
                if amount is None:
                    line.add("invalid_number", key)
                    continue
                if amount >= self.limits["max_quantity"]:
                    line.add("out_of_range", key)
                    continue
                text = _plain(amount)
            elif key == "contact_email" and not _EMAIL.fullmatch(text):
                line.add("invalid_email", key)
            values[key] = text
        if self.partner and "contact_name" not in values and not raw.get("contact_name", "").strip():
            if any(raw.get(f"contact_{part}", "").strip() for part in _CONTACT[1:]):
                line.add("contact_name_required", "contact_name")
        return values

    # -- rapprochement ----------------------------------------------------------------------------
    def match(self, line: Line, values: Mapping[str, str]) -> tuple[Mapping[str, Any] | None, bool]:
        """(enregistrement rapproché, doublon probable sans rapprochement)."""
        code = values.get("code", "")
        nif = normalize(values.get("nif", ""))
        name = normalize(values.get("name", ""))
        similar = bool(
            self.partner and ((nif and nif in self.index.by_nif) or (name and name in self.index.by_name))
        )
        if code:
            found = self.index.by_code.get(code)
            if found is not None and found.get("deleted"):
                line.add("code_deleted", "code")
                return None, False
            if found is None and similar:
                line.add("possible_duplicate")
            return found, False
        if self.template.id != "customers":
            return None, False  # code obligatoire : l'erreur « required » est déjà posée
        candidates = self.index.by_nif.get(nif, []) if nif else []
        if len(candidates) > 1:
            line.add("ambiguous_match", "nif")
            return None, False
        if candidates:
            line.add("matched_by_nif", "nif")
            return candidates[0], False
        return None, similar

    # -- création ---------------------------------------------------------------------------------
    def create(self, line: Line, values: Mapping[str, str]) -> None:
        data: dict[str, Any] = {}
        merged = {**self.defaults, **values}
        if self.template.id == "customers" and "payment_terms_label" not in merged:
            merged["payment_terms_label"] = f"Net {merged['payment_terms_days']} jours"
        if self.template.id == "articles":
            self._check_places(line, merged.get("reorder_threshold"), int(merged["quantity_decimals"]))
        for key, item in self.fields.items():
            if key in merged and not item.param.startswith("contact."):
                data[item.param] = merged[key]
        contact = self._file_contact(values)
        if contact is not None:
            data["contacts"] = [contact]
        line.data = data

    @staticmethod
    def _file_contact(values: Mapping[str, str]) -> dict[str, str | None] | None:
        if "contact_name" not in values:
            return None
        return {part: values.get(f"contact_{part}") for part in _CONTACT}

    def _check_places(self, line: Line, threshold: str | None, decimals: int) -> None:
        if threshold is not None and _places(Decimal(threshold)) > decimals:
            line.add("too_many_decimals", "reorder_threshold")

    # -- mise à jour ------------------------------------------------------------------------------
    def update(self, line: Line, values: Mapping[str, str], record: Mapping[str, Any]) -> None:
        current: Mapping[str, str | None] = record["values"]
        data: dict[str, Any] = {}

        def differs(key: str) -> bool:
            before, after = current.get(key), values[key]
            if key == "reorder_threshold" and before is not None:
                return Decimal(before) != Decimal(after)
            return (before or "") != after

        def change(key: str, after: str) -> None:
            line.differences.append({"field": key, "before": current.get(key), "after": after})

        for key, item in self.fields.items():
            if key == "code" or key not in values or item.param.startswith("contact."):
                continue
            if self.template.id == "articles" and key in _FROZEN_ARTICLE:
                if differs(key):
                    line.add("field_not_updatable", key)
                continue
            if differs(key):
                data[item.param] = values[key]
                if key != "payment_terms_label":
                    change(key, values[key])
        if self.template.id == "customers":
            self._label(values, current, data, change)
        if self.template.id == "articles" and "reorder_threshold" in data:
            self._check_places(line, data["reorder_threshold"], int(str(current["quantity_decimals"])))
        self._contacts(line, values, record, data)
        line.data = data

    @staticmethod
    def _label(values: Mapping[str, str], current: Mapping[str, str | None], data: dict[str, Any], change: Any) -> None:
        """``update_customer`` recalcule le libellé dès qu'un délai est passé sans libellé."""
        given = values.get("payment_terms_label")
        if "payment_terms_days" in data:
            result = given if given is not None else f"Net {data['payment_terms_days']} jours"
            if given is not None:
                data["payment_terms_label"] = given
        else:
            result = given if given is not None else current.get("payment_terms_label") or ""
        if result != (current.get("payment_terms_label") or ""):
            change("payment_terms_label", result)

    def _contacts(
        self, line: Line, values: Mapping[str, str], record: Mapping[str, Any], data: dict[str, Any]
    ) -> None:
        contact = self._file_contact(values)
        if contact is None:
            return
        existing: list[dict[str, str | None]] = [dict(c) for c in record.get("contacts", [])]
        name = normalize(str(contact["name"]))
        position = next((i for i, c in enumerate(existing) if normalize(str(c["name"] or "")) == name), None)
        before = None if position is None else existing[position]
        after = dict(before or {part: None for part in _CONTACT})
        after.update({k: v for k, v in contact.items() if v is not None and (k != "name" or before is None)})
        if before is not None and all((before[p] or "") == (after[p] or "") for p in _CONTACT):
            return
        if self.template.id == "suppliers":
            line.add("contact_not_updatable", "contact_name")
            return
        if position is None:
            existing.append(after)
        else:
            existing[position] = after
        data["contacts"] = existing

        def shown(item: Mapping[str, str | None] | None) -> str | None:
            return None if item is None else " / ".join(item[p] or "" for p in _CONTACT)

        line.differences.append({"field": "contact_name", "before": shown(before), "after": shown(after)})


def _identity(values: Mapping[str, str]) -> list[tuple[str, str]]:
    """Clés « NIF » et « nom » d'une ligne, normalisées (les valeurs vides sont ignorées)."""
    return [(k, normalize(values.get(k, ""))) for k in ("nif", "name") if normalize(values.get(k, ""))]


def analyze(
    template: Template,
    mode: Mode,
    columns: Mapping[str, int | None],
    rows: Sequence[Sequence[str]],
    records: Sequence[Mapping[str, Any]],
    defaults: Mapping[str, str],
    limits: Mapping[str, int],
) -> Analysis:
    """``rows`` : lignes de données de la feuille (``rows[i]`` est la ligne ``i + 2``). Les lignes vides sont sautées."""
    analyzer = _Analyzer(template, mode, records, defaults, limits)
    prepared: list[tuple[Line, dict[str, str], Mapping[str, Any] | None, bool]] = []
    blank = 0
    for offset, row in enumerate(rows):
        if not any(cell.strip() for cell in row):
            blank += 1
            continue
        raw = {k: row[c] for k, c in columns.items() if c is not None and c < len(row)}
        line = Line(number=offset + 2)
        values = analyzer.clean(line, raw)
        line.key = raw.get("code", "").strip()
        line.label = raw.get("name", "").strip()
        record, similar = analyzer.match(line, values)
        prepared.append((line, values, record, similar))

    # Doublons DANS le fichier : toutes les occurrences sont rejetées (aucun choix arbitraire).
    def keys(values: Mapping[str, str], record: Mapping[str, Any] | None) -> set[tuple[str, str]]:
        found: set[tuple[str, str]] = set()
        if values.get("code"):
            found.add(("code", values["code"]))
        if record is not None:
            found.add(("code", str(record["id"])))
        return found

    seen: Counter[tuple[str, str]] = Counter(k for _, v, r, _ in prepared for k in keys(v, r))
    nifs: Counter[str] = Counter(normalize(v.get("nif", "")) for _, v, _, _ in prepared)
    identities: Counter[tuple[str, str]] = Counter(k for _, v, _, _ in prepared for k in _identity(v))

    for line, values, record, similar in prepared:
        # Client sans code : un même NIF ou un même nom ailleurs dans le fichier interdit de le créer.
        codeless = template.id == "customers" and not values.get("code")
        if any(seen[k] > 1 for k in keys(values, record)) or (
            codeless and any(identities[k] > 1 for k in _identity(values))
        ):
            line.add("duplicate_in_file", "code" if values.get("code") else None)
        elif values.get("nif") and nifs[normalize(values["nif"])] > 1:
            line.add("nif_repeated", "nif")
        if record is not None:
            line.existing_id = str(record["id"])
            line.existing_version = record.get("version")
            line.existing_fingerprint = fingerprint(record)
        if line.failed:
            line.action = "reject"
        elif record is None and similar:
            line.action = "skip"
            line.add("possible_duplicate")
        elif record is None:
            analyzer.create(line, values)
            line.action = "reject" if line.failed else "create"
        elif mode == "add_only":
            line.action = "skip"
            line.add("already_exists")
        else:
            if not record.get("active", True):
                line.add("inactive_record")
            analyzer.update(line, values, record)
            if line.failed:
                line.action = "reject"
            elif line.differences:
                line.action = "update"
            else:
                line.action = "skip"
                line.add("unchanged")
        if line.action != "create" and line.action != "update":
            line.data, line.differences = {}, []
    return Analysis([p[0] for p in prepared], blank)
