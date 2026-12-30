// Textes du module Stock (en).
export const enStock = {
  "code": "Code",
  "name": "Name",
  "unit": "Unit",
  "currency": "Currency",
  "onHand": "On hand",
  "threshold": "Reorder level",
  "state": "Status",
  "actions": "Actions",
  "active": "Active",
  "inactive": "Deactivated",
  "edit": "Edit",
  "deactivate": "Deactivate",
  "reactivate": "Reactivate",
  "more": "Show more",
  "save": "Save",
  "choose": "Choose",
  "confirm": "Confirm",
  "number": "Number",
  "date": "Date",
  "type": "Type",
  "item": "Item",
  "warehouse": "Warehouse",
  "target": "Destination warehouse",
  "quantity": "Quantity",
  "unitCost": "Unit cost",
  "change": "Change",
  "after": "Balance",
  "reason": "Reason",
  "items": {
    "title": "Items and warehouses",
    "heading": "Items",
    "new": "New item",
    "edit": "Edit item",
    "help": "An alert shows when total stock reaches the reorder level.",
    "empty": "No items.",
    "level": "{{warehouse}}: {{quantity}}"
  },
  "warehouses": {
    "heading": "Warehouses",
    "code": "New warehouse code",
    "name": "New warehouse name",
    "add": "Add warehouse"
  },
  "movements": {
    "title": "Stock movements",
    "heading": "Movement log",
    "new": "New movement",
    "help": "A recorded movement cannot be edited: correct it with a reverse movement.",
    "empty": "No movements.",
    "record": "Record movement"
  },
  "kinds": {
    "receipt": "Stock in",
    "issue": "Stock out",
    "transfer": "Transfer"
  },
  "types": {
    "RECEIPT": "Stock in",
    "ISSUE": "Stock out",
    "TRANSFER_IN": "Transfer in",
    "TRANSFER_OUT": "Transfer out",
    "ADJUSTMENT": "Adjustment",
    "REVALUATION": "Revaluation"
  },
  "statuses": {
    "DRAFT": "In progress",
    "VALIDATED": "Validated",
    "CANCELLED": "Cancelled"
  },
  "counts": {
    "title": "Stock counts",
    "heading": "Count sheets",
    "empty": "No stock counts.",
    "open": "Open a count",
    "show": "View sheet",
    "sheet": "Sheet for warehouse {{warehouse}}",
    "atOpening": "At opening",
    "current": "Current balance",
    "counted": "Counted quantity",
    "countedFor": "Counted for {{code}}",
    "saved": "Saved: {{quantity}}",
    "otherItem": "Other item found",
    "add": "Add to sheet",
    "validate": "Validate count",
    "cancel": "Cancel count",
    "validateHelp": "Each counted line replaces the current balance through an adjustment movement. This is final.",
    "cancelHelp": "The sheet is discarded and stock is not changed.",
    "moved": "Stock has moved since opening: check that the counted quantities include those movements."
  },
  "alerts": {
    "title": "Stock alerts",
    "heading": "Items to reorder",
    "help": "Active items whose total is at or below the reorder level.",
    "empty": "No alerts."
  }
} as const;

export const enStockErrors = {
  "insufficient_stock": "Not enough stock for this operation.",
  "stock_inactive": "This item or warehouse is deactivated.",
  "stock_conflict_error": "Not possible in the current stock state: duplicate, remaining stock or sheet already closed.",
  "stock_not_found_error": "Item, warehouse or sheet not found.",
  "stock_validation_error": "Some stock details are invalid. Check quantities, decimals and cost."
} as const;
