"""Modèles d'import clients, fournisseurs et articles (brique H2, ADR-045). Aucune écriture de données.

Chaque champ correspond à un paramètre RÉELLEMENT accepté par le service métier qui écrira la ligne (H4) ; un test
compare ces listes aux signatures. La Plateforme n'importe aucun module métier (R1) : la liste est déclarée ici.

Le classeur généré a deux feuilles : la première ne contient QUE les en-têtes (c'est elle qui sera importée), la
seconde décrit les colonnes et donne un exemple fictif, qui ne peut donc jamais être importé par mégarde.
"""

from __future__ import annotations

import io
from dataclasses import dataclass
from typing import Any, Literal

from vorpal.plateforme.imports.errors import ImportRefused

Language = Literal["fr", "en"]
ModelId = Literal["customers", "suppliers", "articles"]
REQUIRED_MARK = " *"
_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r", "\n")


def neutralize(value: str) -> str:
    """Contrat ``docs/contrats/neutralisation_formules.json`` (nature « texte »)."""
    if value and value.lstrip(" ").startswith(_FORMULA_PREFIXES):
        return "'" + value
    return value


@dataclass(frozen=True)
class Field:
    key: str
    param: str  # paramètre du service métier (« contact.x » : attribut du contact)
    fr: str
    en: str
    help_fr: str
    help_en: str
    example: str
    synonyms: tuple[str, ...] = ()
    required: bool = False

    def label(self, language: Language) -> str:
        return self.en if language == "en" else self.fr

    def help(self, language: Language) -> str:
        return self.help_en if language == "en" else self.help_fr


@dataclass(frozen=True)
class Template:
    id: ModelId
    module: str  # module qui doit tourner pour l'entreprise
    fr: str
    en: str
    fields: tuple[Field, ...]

    def label(self, language: Language) -> str:
        return self.en if language == "en" else self.fr


def _partner(code_param: str, *, code_required: bool, example: str) -> tuple[Field, ...]:
    """Champs communs aux clients et aux fournisseurs."""
    return (
        Field("code", code_param, "Code", "Code",
              "Identifiant unique." + ("" if code_required else " Vide : généré."),
              "Unique identifier." + ("" if code_required else " Empty: generated."), example,
              ("identifiant", "id", "reference", "ref", "code client" if not code_required else "code fournisseur"),
              code_required),
        Field("name", "name", "Nom", "Name", "Nom ou raison sociale.", "Name or company name.",
              "EXEMPLE Société Fictive",
              ("raison sociale", "nom complet", "denomination", "company name", "full name",
               "nom client" if not code_required else "nom fournisseur",
               "client" if not code_required else "fournisseur",
               "customer" if not code_required else "supplier"), True),
        Field("nif", "nif", "NIF", "Tax ID", "Numéro d'impôt.", "Tax identification number.", "A0000000X",
              ("numero impot", "numero d impot", "numero fiscal", "tax number", "vat number")),
        Field("rccm", "rccm", "RCCM", "Trade register", "Registre du commerce.", "Trade register number.",
              "CD/XXX/RCCM/00-A-000", ("registre de commerce", "registre du commerce", "rccm number")),
        Field("address", "address", "Adresse", "Address", "Adresse postale.", "Postal address.",
              "1, avenue de l'Exemple", ("adresse postale", "postal address")),
        Field("payment_terms_days", "payment_terms_days", "Délai de paiement (jours)", "Payment terms (days)",
              "Nombre entier, 0 ou plus.", "Whole number, 0 or more.", "30",
              ("delai de paiement", "delai paiement", "payment days", "payment terms", "echeance jours")),
        Field("preferred_currency", "preferred_currency", "Devise", "Currency", "USD ou CDF.", "USD or CDF.",
              "USD", ("devise preferee", "monnaie", "preferred currency")),
        Field("contact_name", "contact.name", "Nom du contact", "Contact name",
              "Personne à contacter (obligatoire si un autre champ contact est rempli).",
              "Contact person (required if another contact field is filled).", "EXEMPLE Personne",
              ("contact", "personne de contact", "contact person")),
        Field("contact_email", "contact.email", "E-mail du contact", "Contact email", "Adresse e-mail.",
              "Email address.", "exemple@exemple.cd", ("email", "e mail", "courriel", "mail", "adresse email")),
        Field("contact_phone", "contact.phone", "Téléphone du contact", "Contact phone", "Numéro de téléphone.",
              "Phone number.", "0990 000 000", ("telephone", "tel", "phone", "phone number", "mobile", "gsm")),
        Field("contact_role", "contact.role", "Fonction du contact", "Contact role", "Fonction.", "Job title.",
              "Comptable", ("fonction", "role", "poste", "job title")),
    )


_CUSTOMERS = _partner("customer_id", code_required=False, example="EXEMPLE-C001")
_CUSTOMER_TERMS = Field(
    "payment_terms_label", "payment_terms_label", "Libellé de paiement", "Payment terms label",
    "Texte libre. Vide : « Net N jours ».", "Free text. Empty: “Net N jours”.", "Net 30 jours",
    ("conditions de paiement", "libelle paiement"),
)

TEMPLATES: dict[str, Template] = {
    "customers": Template("customers", "ventes", "Clients", "Customers", (*_CUSTOMERS, _CUSTOMER_TERMS)),
    "suppliers": Template(
        "suppliers", "achats", "Fournisseurs", "Suppliers",
        _partner("supplier_id", code_required=True, example="EXEMPLE-F001"),
    ),
    "articles": Template("articles", "stock", "Articles", "Items", (
        Field("code", "code", "Code article", "Item code", "Code unique de l'article.", "Unique item code.",
              "EXEMPLE-A001", ("code", "reference", "ref", "sku", "item_code", "code produit"), True),
        Field("name", "name", "Désignation", "Name", "Nom de l'article.", "Item name.", "EXEMPLE Article",
              ("nom", "nom article", "article", "libelle", "item name", "product name", "produit"), True),
        Field("unit", "unit", "Unité", "Unit", "Unité de gestion. Vide : unité par défaut.",
              "Stock unit. Empty: default unit.", "pièce", ("unite de mesure", "uom", "unit of measure")),
        Field("currency", "currency", "Devise", "Currency", "USD ou CDF. Vide : devise par défaut.",
              "USD or CDF. Empty: default.", "USD", ("monnaie", "devise de valorisation")),
        Field("quantity_decimals", "quantity_decimals", "Décimales de quantité", "Quantity decimals",
              "Nombre entier. Vide : valeur par défaut.", "Whole number. Empty: default.", "3",
              ("decimales", "decimals", "precision")),
        Field("category", "category", "Catégorie", "Category", "Famille d'articles.", "Item family.",
              "Divers", ("famille", "family", "groupe")),
        Field("reorder_threshold", "reorder_threshold", "Seuil de réapprovisionnement", "Reorder threshold",
              "Quantité d'alerte, 0 ou plus.", "Alert quantity, 0 or more.", "10",
              ("seuil", "stock minimum", "stock min", "minimum stock", "reorder level", "seuil d alerte")),
    )),
}

_TEXTS: dict[Language, dict[str, Any]] = {
    "fr": {
        "file": "modele", "help": "Aide", "yes": "Oui", "no": "Non",
        "head": ("Colonne", "Obligatoire", "Description", "Exemple FICTIF"),
        "note": "Saisissez vos données dans la première feuille. Cette feuille d'aide n'est jamais importée. "
                "Les colonnes suivies de * sont obligatoires.",
    },
    "en": {
        "file": "template", "help": "Help", "yes": "Yes", "no": "No",
        "head": ("Column", "Required", "Description", "FICTITIOUS example"),
        "note": "Type your data in the first sheet. This help sheet is never imported. "
                "Columns marked * are required.",
    },
}


def header(item: Field, language: Language) -> str:
    return item.label(language) + (REQUIRED_MARK if item.required else "")


def filename(template: Template, language: Language) -> str:
    return f"{_TEXTS[language]['file']}_{template.label(language).lower()}.xlsx"


def build_template(template: Template, language: Language) -> bytes:
    """Classeur du modèle. ``openpyxl`` est importé à la demande (l'API démarre sans lui)."""
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Font, PatternFill
        from openpyxl.utils import get_column_letter
    except ImportError as exc:
        raise ImportRefused("service_unavailable", "La génération Excel n'est pas installée.", 503) from exc

    texts = _TEXTS[language]
    bold = Font(bold=True)
    required_fill = PatternFill("solid", fgColor="FFF2CC")

    def write(sheet: Any, row: int, column: int, value: str) -> Any:
        cell = sheet.cell(row=row, column=column, value=neutralize(value))
        cell.data_type = "s"  # jamais de formule
        return cell

    workbook = Workbook()
    workbook.properties.creator = "Vorpal Business Management"
    data: Any = workbook.active
    data.title = template.label(language)
    for column, item in enumerate(template.fields, 1):
        cell = write(data, 1, column, header(item, language))
        cell.font = bold
        if item.required:
            cell.fill = required_fill
        dimension = data.column_dimensions[get_column_letter(column)]
        dimension.width = max(16, len(header(item, language)) + 3)
        dimension.number_format = "@"  # la saisie reste du texte : les zéros de tête des codes sont gardés
    data.freeze_panes = "A2"

    guide = workbook.create_sheet(texts["help"])
    write(guide, 1, 1, texts["note"])
    for column, title in enumerate(texts["head"], 1):
        write(guide, 2, column, title).font = bold
    for row, item in enumerate(template.fields, 3):
        values = (item.label(language), texts["yes" if item.required else "no"], item.help(language), item.example)
        for column, value in enumerate(values, 1):
            write(guide, row, column, value).alignment = Alignment(vertical="top")
    for letter, width in zip("ABCD", (30, 14, 70, 28), strict=True):
        guide.column_dimensions[letter].width = width

    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()
