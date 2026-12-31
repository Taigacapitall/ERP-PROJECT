// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { DebtsScreen } from "@/features/achats/DebtsScreen";
import { OrdersScreen } from "@/features/achats/OrdersScreen";
import { fr } from "@/i18n/locales/fr";

import { json } from "./auth/fake-api";
import { harness } from "./ventes/harness";

afterEach(cleanup);

const EMPTY = { items: [], next_cursor: null, has_more: false };
const order = {
  id: "o1", number: "BC-2026-00001", supplier_id: "s1", order_date: "2026-12-29", currency: "USD",
  status: "CONFIRMED", notes: "", total_ht: "50.00", total_vat: "8.00", total_ttc: "58.00", version: 1,
  updated_at: "2026-12-29T00:00:00Z", deleted_at: null,
  lines: [{ line_id: "o1-1", item_code: "A", designation: "Câble", quantity_ordered: "10", quantity_received: "0",
    unit_price_ht: "5", vat_rate: "0.16", discount_rate: "0" }],
};
const ORDERS = "/api/v1/purchases/orders";

describe("écrans Achats", () => {
  it("réception partielle : chaîne décimale et clé d'idempotence", async () => {
    const kit = harness({ permissions: ["achats.view", "achats.receive"] });
    kit.api.on("GET", ORDERS, json({ ...EMPTY, items: [order] }));
    kit.api.on("GET", "/api/v1/purchases/suppliers", json(EMPTY));
    kit.api.on("POST", `${ORDERS}/o1/receipts`, json({}, 201));
    render(<OrdersScreen />, { wrapper: kit.wrapper });
    expect(screen.queryByRole("button", { name: fr.achats.addOrder })).toBeNull();
    fireEvent.click(await screen.findByRole("button", { name: "Réceptionner BC-2026-00001" }));
    fireEvent.change(screen.getByLabelText(/Câble/), { target: { value: "4,5" } });
    fireEvent.click(screen.getByRole("button", { name: fr.achats.saveReceipt }));
    await waitFor(() => { expect(kit.api.callsTo("POST", `${ORDERS}/o1/receipts`)).toHaveLength(1); });
    expect(kit.api.callsTo("POST", `${ORDERS}/o1/receipts`)[0]?.headers.get("Idempotency-Key")).toBeTruthy();
  });

  it("dettes : une ligne par devise, aucune addition", async () => {
    const kit = harness({ permissions: ["achats.view"] });
    const debt = { supplier_id: "s1", supplier_name: "Alpha", total_ttc: "10.00" };
    kit.api.on("GET", "/api/v1/purchases/debts", json({ items: [{ ...debt, currency: "USD" }, { ...debt, currency: "CDF" }] }));
    render(<DebtsScreen />, { wrapper: kit.wrapper });
    expect(await screen.findAllByRole("cell", { name: "Alpha" })).toHaveLength(2);
  });
});
