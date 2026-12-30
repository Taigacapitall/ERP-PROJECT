// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { CountsScreen } from "@/features/stock/CountsScreen";
import { MovementsScreen } from "@/features/stock/MovementsScreen";

import { json } from "./auth/fake-api";
import { harness } from "./ventes/harness";

afterEach(cleanup);

const BASE = "/api/v1/stock";
const stamp = { version: 1, etag: '"v1"', updated_at: "1970-01-01T00:00:00Z" };
const page = (items: unknown[]) => json({ items, next_cursor: null, has_more: false });
const count = {
  id: "c1", number: null, warehouse_code: "W1", count_date: "2026-12-29", status: "DRAFT", notes: "",
  lines: [{ item_code: "A1", theoretical_quantity: "10", current_quantity: "8", counted_quantity: "7", unit_cost: null, moved: true }],
};

describe("stock", () => {
  it("sans stock.create, aucun bouton de mouvement", async () => {
    const reader = harness({ permissions: ["stock.view"] });
    reader.api.on("GET", `${BASE}/movements`, page([]));
    render(<MovementsScreen />, { wrapper: reader.wrapper });
    expect(await screen.findByText("Aucun mouvement.")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Nouveau mouvement" })).toBeNull();
  });

  it("inventaire : signale le stock bougé et ne valide qu'après confirmation, avec clé d'idempotence", async () => {
    const counter = harness({ permissions: ["stock.view", "stock.inventory"] });
    counter.api.on("GET", `${BASE}/counts`, page([{ ...count, ...stamp, lines: undefined }]));
    counter.api.on("GET", `${BASE}/counts/c1`, json(count));
    counter.api.on("GET", `${BASE}/warehouses`, json({ items: [] }));
    counter.api.on("GET", `${BASE}/items`, page([]));
    counter.api.on("POST", `${BASE}/counts/c1/validate`, json({ ...count, status: "VALIDATED" }));
    render(<CountsScreen />, { wrapper: counter.wrapper });
    fireEvent.click(await screen.findByRole("button", { name: "Voir la fiche" }));
    fireEvent.click(await screen.findByRole("button", { name: "Valider l’inventaire" }));
    expect(screen.getByText(/Le stock a bougé/)).toBeTruthy();
    expect(counter.api.callsTo("POST", `${BASE}/counts/c1/validate`)).toHaveLength(0);
    fireEvent.click(screen.getByRole("button", { name: "Confirmer" }));
    await waitFor(() => { expect(counter.api.callsTo("POST", `${BASE}/counts/c1/validate`)).toHaveLength(1); });
    expect(counter.api.callsTo("POST", `${BASE}/counts/c1/validate`)[0]?.headers.get("Idempotency-Key")).toBeTruthy();
  });
});
