import type { Catalog, PurchaseOrder } from "./api";

export interface Issue {
  readonly kind: "warehouseMissing" | "warehouseInactive" | "itemMissing" | "itemInactive" | "currency";
  readonly code: string;
  readonly name: string;
  readonly lineIds: readonly string[];
}

export function receiptIssues(order: PurchaseOrder, catalog: Catalog | undefined): Issue[] {
  if (catalog?.stock_enabled !== true) return [];
  const goods = order.lines.filter((line) => line.stocked);
  if (goods.length === 0) return [];
  const issues: Issue[] = [];
  if (catalog.warehouse !== "ok") {
    const kind = catalog.warehouse === "missing" ? "warehouseMissing" : "warehouseInactive";
    issues.push({ kind, code: catalog.warehouse_code, name: catalog.warehouse_code, lineIds: goods.map((line) => line.line_id) });
  }
  for (const line of goods) {
    const code = line.item_code.trim().toUpperCase();
    const item = catalog.items.find((found) => found.code === code);
    const kind =
      item === undefined ? "itemMissing" : !item.is_active ? "itemInactive" : item.currency !== order.currency ? "currency" : null;
    if (kind !== null) issues.push({ kind, code, name: line.designation, lineIds: [line.line_id] });
  }
  return issues;
}

