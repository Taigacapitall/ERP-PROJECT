// Textes de l'écran d'import (en).
export const enImports = {
  "title": "Import data",
  "loading": "Loading…",
  "retry": "Try again",
  "back": "Back to imports",
  "forbidden": "You are not allowed to import data. Ask an administrator.",
  "offline": "Connection lost: import actions are disabled until the network is back.",
  "readOnly": "Read-only subscription: importing is not possible.",
  "noTemplate": "None of the modules open to your account accepts an import.",
  "new": {
    "title": "New import",
    "template": "Data type",
    "mode": "Existing records",
    "download": "Download the Excel template",
    "file": "File to import (Excel or CSV)"
  },
  "modes": {
    "add_only": "Leave them unchanged",
    "update": "Update them"
  },
  "columns": {
    "title": "Column mapping",
    "field": "Field",
    "column": "File column",
    "for": "Column for {{field}}",
    "required": "(required)",
    "none": "Do not import",
    "unnamed": "Column {{number}}",
    "ambiguous": "Please check, several columns could match: {{fields}}.",
    "ignored": "Ignored columns: {{columns}}.",
    "missing": "Required fields without a column: {{fields}}.",
    "prepare": "Prepare the preview",
    "preparing": "Analysing…"
  },
  "counts": {
    "total": "Rows read",
    "warnings": "With warnings",
    "blank": "Blank rows"
  },
  "actions": {
    "create": "To create",
    "update": "To update",
    "skip": "Skipped",
    "reject": "Rejected"
  },
  "table": {
    "line": "Row",
    "code": "Code",
    "name": "Name",
    "action": "Action",
    "details": "Details",
    "result": "Result"
  },
  "preview": {
    "lines": "Row preview",
    "filter": "Filter rows",
    "all": "All",
    "empty": "No row matches this filter.",
    "difference": "{{field}}: “{{before}}” becomes “{{after}}”",
    "emptyValue": "empty",
    "fieldProblem": "{{field}}: {{message}}",
    "noRight": "You are not allowed to create this data: your account cannot confirm.",
    "nothing": "There is no row to create or update.",
    "confirm": "Import rows ({{count}})",
    "confirmTitle": "Confirm the import",
    "confirmBody": "Creations: {{create}}. Updates: {{update}}. Rejected rows will not be imported. This writes to your data.",
    "confirmAction": "Confirm",
    "report": "Download the CSV report",
    "cancel": "Cancel the batch",
    "cancelTitle": "Cancel this batch?",
    "cancelBody": "Nothing will be imported. You will have to send the file again."
  },
  "severity": {
    "error": "Error: {{message}}",
    "warning": "Warning: {{message}}"
  },
  "batch": {
    "title": "{{name}} — {{state}}",
    "expired": "This preview has expired and can no longer be confirmed. Send the file again.",
    "cancelled": "This batch was cancelled. Nothing was imported."
  },
  "states": {
    "validating": "Being analysed",
    "ready": "To be confirmed",
    "cancelled": "Cancelled",
    "expired": "Expired",
    "running": "Importing",
    "succeeded": "Completed",
    "partial": "Partial",
    "failed": "Failed"
  },
  "execution": {
    "refresh": "Refresh progress",
    "progress": "Progress",
    "ratio": "{{processed}} of {{total}}",
    "queued": "Waiting to start. Refresh to follow it; you can leave this page and come back later.",
    "running": "Import in progress. Refresh to follow it; you can leave this page and come back later.",
    "succeeded": "All planned rows were imported.",
    "partial": "Some rows were not imported.",
    "failed": "No row was imported.",
    "restart": "Restart if the import is stuck",
    "resume": "Retry the rows not imported",
    "report": "Download the CSV result",
    "lines": "Result per row"
  },
  "results": {
    "done": "Imported",
    "conflict": "In conflict",
    "failed": "Refused",
    "pending": "Pending",
    "not_executed": "Not executed",
    "skipped": "Skipped",
    "rejected": "Rejected at preview"
  },
  "recent": {
    "title": "Recent imports",
    "empty": "No recent import.",
    "date": "Date",
    "rows": "Rows",
    "state": "Status",
    "actions": "Actions",
    "open": "Open",
    "openOne": "Open the {{name}} import from {{date}}"
  },
  "pager": {
    "label": "Pages",
    "previous": "Previous page",
    "next": "Next page",
    "page": "Page {{page}}"
  },
  "problems": {
    "required": "required field is empty",
    "too_long": "value too long",
    "invalid_number": "invalid number (examples: 12 or 12,5)",
    "invalid_integer": "a whole number, 0 or more, is expected",
    "out_of_range": "value out of range",
    "too_many_decimals": "too many decimals for this item",
    "invalid_currency": "unsupported currency (USD or CDF)",
    "formula_error": "the cell contains a formula error",
    "contact_name_required": "the contact name is required",
    "duplicate_in_file": "several rows point to the same record",
    "ambiguous_match": "several records match: give the code",
    "code_deleted": "code reserved by a deleted record",
    "already_exists": "already exists: left unchanged",
    "unchanged": "already exists and nothing changes",
    "possible_duplicate": "a record with the same tax ID or name exists",
    "matched_by_nif": "no code: matched by tax ID",
    "nif_repeated": "this tax ID appears on several rows",
    "invalid_email": "e-mail address to check",
    "inactive_record": "the existing record is deactivated",
    "field_not_updatable": "field cannot be changed: value ignored",
    "contact_not_updatable": "supplier contacts cannot be changed: value ignored"
  },
  "reasons": {
    "already_exists": "A record with this code already exists.",
    "changed_since_preview": "The record changed since the preview.",
    "invalid_value": "A value was refused.",
    "refused_by_rule": "Refused by a business rule.",
    "rejected_by_database": "Refused by the database.",
    "permission_revoked": "The required rights were removed.",
    "company_unavailable": "The company no longer accepts changes.",
    "module_unavailable": "The module is no longer available.",
    "execution_error": "Technical error: retry the import."
  },
  "fileWarnings": {
    "macros_ignored": "Macros in the file were ignored.",
    "formulas_without_value": "Some formulas have no saved value.",
    "formula_errors": "Some cells contain a formula error.",
    "precision_risk": "Very long numbers may have lost precision in Excel."
  }
};

export const enImportsErrors = {
  "ambiguous_separator": "The column separator of the file could not be determined.",
  "analysis_timeout": "Analysing the file took too long: file refused.",
  "archive_rejected": "This workbook is refused for security reasons.",
  "batch_already_executed": "This batch has already been run.",
  "batch_cancelled": "This batch is cancelled.",
  "batch_expired": "This batch has expired. Send the file again.",
  "batch_not_found": "Import batch not found.",
  "batch_not_ready": "This batch is not ready.",
  "batch_running": "This batch is being imported.",
  "cell_too_long": "A cell in the file is too long.",
  "file_too_large": "The file is too large.",
  "file_unreadable": "The file is unreadable or damaged.",
  "import_storage_failed": "The batch could not be saved. Try again.",
  "invalid_mapping": "The column mapping is invalid.",
  "invalid_upload": "Invalid upload: choose a single file.",
  "no_data_rows": "The file has no data row.",
  "nothing_to_import": "There is nothing to import in this batch.",
  "server_busy": "The server is busy with other files. Try again shortly.",
  "support_import_forbidden": "Support access cannot import.",
  "template_not_found": "This import template is not available.",
  "too_many_columns": "The file has too many columns.",
  "too_many_open_batches": "Too many pending batches. Confirm or cancel one.",
  "too_many_rows": "The file has too many rows (50,000 at most).",
  "upload_timeout": "The upload took too long. Try again."
};
