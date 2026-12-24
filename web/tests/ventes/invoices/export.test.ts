import { describe, expect, it } from "vitest";

import { NO_BAR_FILTERS, toExportParams } from "@/features/ventes/invoices/invoiceExport";

describe("export des factures : état de la table → paramètres (C-7)", () => {
  it("sans filtre : aucun paramètre", () => {
    expect(toExportParams(NO_BAR_FILTERS, [])).toEqual({});
  });

  it("chaque filtre exprimable est transmis", () => {
    const bar = { status: "VALIDATED", type: "vente", currency: "", from: "2026-01-01", to: "2026-12-31", customerId: "c1" } as const;
    expect(toExportParams(bar, [])).toEqual({
      customer_id: "c1",
      status: "VALIDATED",
      invoice_type: "vente",
      date_from: "2026-01-01",
      date_to: "2026-12-31",
    });
  });

  it("devise ou numéro : refusé, jamais un export plus large que l'écran", () => {
    expect(toExportParams({ ...NO_BAR_FILTERS, currency: "USD" }, [])).toBeNull();
    expect(toExportParams(NO_BAR_FILTERS, [{ columnId: "number", op: "contains", value: "F-1" }])).toBeNull();
  });
});
