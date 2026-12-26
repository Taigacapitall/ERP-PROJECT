export const enAccounting = {
  "debit": "Debit",
  "credit": "Credit",
  "more": "Load more",
  "loading": "Loading…",
  "entries": {
    "title": "Journal entries",
    "empty": "No entry yet."
  },
  "entry": {
    "new": "New entry",
    "help": "A posted entry cannot be edited: reverse it instead.",
    "journal": "Journal",
    "choose": "Choose…",
    "date": "Date",
    "currency": "Currency",
    "rate": "Rate (1 CDF = ? USD)",
    "label": "Description",
    "line": "Line {{number}}",
    "account": "Account",
    "addLine": "Add line",
    "post": "Post",
    "number": "Number",
    "state": "Status",
    "reverse": "Reverse",
    "reversed": "Reversed",
    "reversal": "Reversal"
  },
  "reverse": {
    "heading": "Reverse {{number}}",
    "help": "A mirror entry will be posted today. The original stays visible.",
    "reason": "Reason",
    "confirm": "Confirm reversal"
  },
  "reports": {
    "title": "Financial reports",
    "notice": "Items pending validation by an OHADA accountant: not an official filing.",
    "kind": "Report",
    "from": "From",
    "to": "To",
    "prefix": "Account prefix",
    "export": "Export (.xlsx)",
    "exportJournal": "Export journal",
    "balanced": "Trial balance is balanced.",
    "unbalanced": "Imbalance detected: have this report checked.",
    "total": "Total",
    "balance": "Balance",
    "heading": "Heading",
    "amount": "Amount",
    "names": {
      "trial-balance": "Trial balance",
      "general-ledger": "General ledger",
      "balance-sheet": "Balance sheet",
      "income-statement": "Income statement"
    },
    "columns": {
      "opening_debit": "Opening debit",
      "opening_credit": "Opening credit",
      "period_debit": "Period debit",
      "period_credit": "Period credit",
      "closing_debit": "Closing debit",
      "closing_credit": "Closing credit"
    }
  },
  "setup": {
    "title": "Accounting setup",
    "periods": "Fiscal years",
    "journals": "Journals",
    "chart": "Chart of accounts",
    "year": "Year",
    "action": "Action",
    "open": "Open",
    "closed": "Closed",
    "close": "Close year",
    "newYear": "New year",
    "add": "Add",
    "lockDate": "Lock through",
    "lock": "Lock",
    "lockedUntil": "Period locked through {{date}}.",
    "closeTitle": "Close fiscal year {{value}}?",
    "lockTitle": "Lock through {{value}}?",
    "irreversible": "This cannot be undone: no entry will be accepted for that period.",
    "code": "Code",
    "name": "Name",
    "kind": "Type",
    "kinds": {
      "sales": "Sales",
      "purchases": "Purchases",
      "cash": "Cash",
      "bank": "Bank",
      "misc": "Miscellaneous",
      "payroll": "Payroll",
      "fixed_assets": "Fixed assets"
    }
  }
} as const;

export const enAccountingErrors = {
  "accounting_validation_error": "Invalid accounting input (account, currency, rate or size).",
  "unbalanced_entry_error": "Unbalanced entry: debit must equal credit, one side per line.",
  "accounting_not_found_error": "Account, journal or entry not found.",
  "accounting_conflict_error": "The operation conflicts with the ledger state.",
  "period_closed_error": "Closed, locked or missing fiscal period: entry refused.",
  "confirmation_mismatch": "Confirmation does not match.",
  "export_too_large": "Export too large: narrow the period."
} as const;
