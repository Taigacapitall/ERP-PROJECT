export const frAccounting = {
  "debit": "Débit",
  "credit": "Crédit",
  "more": "Charger plus",
  "loading": "Chargement…",
  "entries": {
    "title": "Écritures",
    "empty": "Aucune écriture."
  },
  "entry": {
    "new": "Nouvelle écriture",
    "help": "Une écriture validée ne se modifie pas : on la corrige par extourne.",
    "journal": "Journal",
    "choose": "Choisir…",
    "date": "Date",
    "currency": "Devise",
    "rate": "Taux (1 CDF = ? USD)",
    "label": "Libellé",
    "line": "Ligne {{number}}",
    "account": "Compte",
    "addLine": "Ajouter une ligne",
    "post": "Comptabiliser",
    "number": "Numéro",
    "state": "État",
    "reverse": "Extourner",
    "reversed": "Extournée",
    "reversal": "Extourne"
  },
  "reverse": {
    "heading": "Extourner {{number}}",
    "help": "Une écriture miroir sera créée à la date du jour. L’originale reste visible.",
    "reason": "Motif",
    "confirm": "Confirmer l’extourne"
  },
  "reports": {
    "title": "États comptables",
    "notice": "Points A_VALIDER par un expert-comptable OHADA : ces états ne valent pas liasse officielle.",
    "kind": "État",
    "from": "Du",
    "to": "Au",
    "prefix": "Préfixe de compte",
    "export": "Exporter (.xlsx)",
    "exportJournal": "Exporter le journal",
    "balanced": "Balance équilibrée.",
    "unbalanced": "Déséquilibre détecté : faites vérifier cet état.",
    "total": "Total",
    "balance": "Solde",
    "heading": "Rubrique",
    "amount": "Montant",
    "names": {
      "trial-balance": "Balance générale",
      "general-ledger": "Grand livre",
      "balance-sheet": "Bilan",
      "income-statement": "Compte de résultat"
    },
    "columns": {
      "opening_debit": "Ouverture débit",
      "opening_credit": "Ouverture crédit",
      "period_debit": "Mouvement débit",
      "period_credit": "Mouvement crédit",
      "closing_debit": "Clôture débit",
      "closing_credit": "Clôture crédit"
    }
  },
  "setup": {
    "title": "Paramétrage comptable",
    "periods": "Exercices",
    "journals": "Journaux",
    "chart": "Plan comptable",
    "year": "Exercice",
    "action": "Action",
    "open": "Ouvert",
    "closed": "Clos",
    "close": "Clôturer",
    "newYear": "Nouvel exercice",
    "add": "Ajouter",
    "lockDate": "Verrouiller jusqu’au",
    "lock": "Verrouiller",
    "lockedUntil": "Période verrouillée jusqu’au {{date}}.",
    "closeTitle": "Clôturer l’exercice {{value}} ?",
    "lockTitle": "Verrouiller jusqu’au {{value}} ?",
    "irreversible": "Cette action est définitive : plus aucune écriture ne sera acceptée sur la période.",
    "code": "Code",
    "name": "Libellé",
    "kind": "Type",
    "kinds": {
      "sales": "Ventes",
      "purchases": "Achats",
      "cash": "Caisse",
      "bank": "Banque",
      "misc": "Opérations diverses",
      "payroll": "Paie",
      "fixed_assets": "Immobilisations"
    }
  }
} as const;

export const frAccountingErrors = {
  "accounting_validation_error": "La saisie comptable est invalide (compte, devise, taux ou volume).",
  "unbalanced_entry_error": "Écriture non équilibrée : le débit doit égaler le crédit, un seul côté par ligne.",
  "accounting_not_found_error": "Compte, journal ou écriture introuvable.",
  "accounting_conflict_error": "Opération en conflit avec l’état des comptes.",
  "period_closed_error": "Période close, verrouillée ou sans exercice : écriture refusée.",
  "confirmation_mismatch": "La confirmation ne correspond pas.",
  "export_too_large": "Export trop volumineux : réduisez la période."
} as const;
