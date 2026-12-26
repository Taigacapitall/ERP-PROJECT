// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { EntriesScreen } from "@/features/accounting/EntriesScreen";
import { SetupScreen } from "@/features/accounting/SetupScreen";

import { json } from "./auth/fake-api";
import { harness } from "./ventes/harness";

afterEach(cleanup);

const BASE = "/api/v1/accounting";
const entry = {
  id: "e1", number: "OD-2026-000001", journal_code: "OD", entry_date: "2026-03-10", fiscal_year: "2026",
  currency: "USD", company_currency: "USD", exchange_rate: "1", kind: "NORMAL", label: "Apport", reference: "",
  reversal_of: null, reversed_by: null, total_debit: "100.00", total_credit: "100.00", lines: [],
  version: 1, etag: '"v1"', updated_at: "2026-03-10T10:00:00Z",
};

describe("comptabilité", () => {
  it("lecture seule sans compta.post ; extourne envoyée avec une clé d'idempotence", async () => {
    const reader = harness({ permissions: ["compta.view"] });
    reader.api.on("GET", `${BASE}/entries`, json({ items: [entry], next_cursor: null, has_more: false }));
    render(<EntriesScreen />, { wrapper: reader.wrapper });
    expect(await screen.findByText("OD-2026-000001")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Extourner" })).toBeNull();
    cleanup();

    const poster = harness({ permissions: ["compta.view", "compta.post"] });
    poster.api.on("GET", `${BASE}/entries`, json({ items: [entry], next_cursor: null, has_more: false }));
    poster.api.on("POST", `${BASE}/entries/e1/reverse`, json(entry, 201));
    render(<EntriesScreen />, { wrapper: poster.wrapper });
    fireEvent.click(await screen.findByRole("button", { name: "Extourner" }));
    fireEvent.change(screen.getByLabelText("Motif"), { target: { value: "Erreur" } });
    fireEvent.click(screen.getByRole("button", { name: "Confirmer l’extourne" }));
    await waitFor(() => { expect(poster.api.callsTo("POST", `${BASE}/entries/e1/reverse`)).toHaveLength(1); });
    const call = poster.api.callsTo("POST", `${BASE}/entries/e1/reverse`)[0];
    expect(call?.headers.get("Idempotency-Key")).toBeTruthy();
  });

  it("la clôture exige une confirmation explicite", async () => {
    const admin = harness({ permissions: ["compta.view", "compta.admin"] });
    admin.api.on("GET", `${BASE}/periods`, json({ company_currency: "USD", locked_until: null, fiscal_years: [{ code: "2026", start: "2026-01-01", end: "2026-12-31", status: "OPEN" }] }));
    admin.api.on("GET", `${BASE}/journals`, json({ items: [] }));
    admin.api.on("GET", `${BASE}/accounts`, json({ items: [], next_cursor: null, has_more: false }));
    admin.api.on("POST", `${BASE}/fiscal-years/2026/close`, json({ code: "2026", closing_entry_id: null }));
    render(<SetupScreen />, { wrapper: admin.wrapper });
    fireEvent.click(await screen.findByRole("button", { name: "Clôturer" }));
    expect(admin.api.callsTo("POST", `${BASE}/fiscal-years/2026/close`)).toHaveLength(0);
    const buttons = screen.getAllByRole("button", { name: "Clôturer" });
    fireEvent.click(buttons[buttons.length - 1] as HTMLElement);
    await waitFor(() => { expect(admin.api.callsTo("POST", `${BASE}/fiscal-years/2026/close`)).toHaveLength(1); });
  });
});
