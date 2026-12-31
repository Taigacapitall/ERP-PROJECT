export const enAchats = {
  suppliers: { title: "Suppliers" },
  orders: { title: "Purchase orders" },
  invoices: { title: "Supplier invoices" },
  debts: { title: "Supplier debts" },
  name: "Name", nif: "Tax ID", currency: "Currency", status: "Status", action: "Action", supplier: "Supplier",
  addSupplier: "Add supplier", addOrder: "Create order", addInvoice: "Record invoice",
  addLine: "Add a line", line: "Line {{number}}", item: "Item code", designation: "Description",
  quantity: "Quantity", price: "Unit price excl. tax", number: "Number", date: "Date", due: "Due date",
  total: "Total incl. tax", order: "Received order", reference: "Supplier reference", choose: "Choose…",
  active: "Active", inactive: "Inactive", activate: "Reactivate {{name}}", deactivate: "Deactivate {{name}}",
  confirm: "Confirm {{number}}", cancel: "Cancel {{number}}", receive: "Receive {{number}}",
  receipt: "Goods receipt", saveReceipt: "Validate receipt", close: "Close",
  receivedQuantity: "{{item}}: quantity received now (already {{received}} of {{ordered}})",
  invoicedQuantity: "{{item}}: invoiced quantity (received: {{received}})",
  debtsNote: "Total of recorded, non-cancelled invoices. Supplier payments are not managed.",
  loading: "Loading…", empty: "Nothing to show.", more: "Load more",
  statuses: {
    DRAFT: "Draft", CONFIRMED: "Confirmed", PARTIALLY_RECEIVED: "Partially received", RECEIVED: "Received",
    CANCELLED: "Cancelled", RECORDED: "Recorded",
  },
};
export const enAchatsErrors = {
  purchase_validation: "Purchase entry refused: check the fields.",
  purchase_conflict: "Not possible: quantity, price, reference or status mismatch.",
  purchase_not_found: "Purchase record not found.",
};
