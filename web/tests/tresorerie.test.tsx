// @vitest-environment jsdom
// Session 2 : clôture à l'aveugle, transfert avec change, textes des deux langues.
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { AccountsScreen } from "@/features/tresorerie/AccountsScreen";
import { ALL_CATEGORIES } from "@/features/tresorerie/categories";
import { enTresorerie } from "@/i18n/locales/tresorerie.en";
import { fr } from "@/i18n/locales/fr";

import { json } from "./auth/fake-api";
import { harness } from "./ventes/harness";

afterEach(cleanup);

const BASE = "/api/v1/treasury";
const account = (id: string, name: string, currency: string) => ({
  id, name, kind: "cash", currency, active: true, balance: null, pending: null,
});
const ACCOUNTS = json({ items: [account("a1", "Caisse USD", "USD"), account("a2", "Caisse CDF", "CDF")] });

describe("Trésorerie", () => {
  it("le caissier compte sans voir aucun solde et envoie une chaîne décimale", async () => {
    const kit = harness({ permissions: ["tresorerie.view", "tresorerie.count"] });
    kit.api.on("GET", `${BASE}/accounts`, ACCOUNTS);
    kit.api.on("GET", `${BASE}/closings`, json({ items: [] }));
    kit.api.on("POST", `${BASE}/closings`, json({}, 201));
    render(<AccountsScreen />, { wrapper: kit.wrapper });
    await screen.findByRole("option", { name: "Caisse USD (USD)" });
    expect(screen.queryByText(fr.tresorerie.balance)).toBeNull();
    fireEvent.change(screen.getByLabelText(fr.tresorerie.closingAccount), { target: { value: "a1" } });
    fireEvent.change(screen.getByLabelText(fr.tresorerie.counted), { target: { value: "90,50" } });
    fireEvent.click(screen.getByRole("button", { name: fr.tresorerie.close }));
    await waitFor(() => { expect(kit.api.callsTo("POST", `${BASE}/closings`)).toHaveLength(1); });
    expect(kit.api.callsTo("POST", `${BASE}/closings`)[0]?.headers.get("Idempotency-Key")).toBeTruthy();
  });

  it("un transfert entre devises demande les deux montants", async () => {
    const kit = harness({ permissions: ["tresorerie.view", "tresorerie.record"] });
    kit.api.on("GET", `${BASE}/accounts`, ACCOUNTS);
    render(<AccountsScreen />, { wrapper: kit.wrapper });
    await screen.findByRole("option", { name: "Caisse USD (USD)" });
    fireEvent.change(screen.getByLabelText(fr.tresorerie.type), { target: { value: "transfer" } });
    expect(screen.queryByLabelText(fr.tresorerie.receivedAmount)).toBeNull();
    fireEvent.change(screen.getByLabelText(fr.tresorerie.account), { target: { value: "a1" } });
    fireEvent.change(screen.getByLabelText(fr.tresorerie.toAccount), { target: { value: "a2" } });
    expect(screen.getByLabelText(fr.tresorerie.receivedAmount)).toBeTruthy();
  });

  it("chaque catégorie est traduite dans les deux langues", () => {
    for (const code of ALL_CATEGORIES) {
      expect(fr.tresorerie.categories[code]).toBeTruthy();
      expect(enTresorerie.categories[code]).toBeTruthy();
    }
  });
});
