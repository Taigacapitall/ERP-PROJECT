// @vitest-environment jsdom
// Session 1, corrections 2 et 3 : catalogue du stock, TVA au choix, réception bloquée avec un remède.
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { OrdersScreen } from "@/features/achats/OrdersScreen";
import { fr } from "@/i18n/locales/fr";

import { json } from "./auth/fake-api";
import { harness } from "./ventes/harness";

afterEach(cleanup);

const EMPTY = { items: [], next_cursor: null, has_more: false };
const ORDERS = "/api/v1/purchases/orders";
const SUPPLIER = { id: "s1", name: "Alpha", is_active: true, preferred_currency: "USD" };
const catalog = {
  stock_enabled: true, warehouse: "ok", warehouse_code: "MAIN",
  items: [{ code: "ART1", name: "Câble", unit: "unite", currency: "USD", is_active: true }],
  vat_status: "A_VALIDER",
  vat_choices: [
    { code: "standard_16", rate: "0.16", label_fr: "TVA 16 %", label_en: "VAT 16%" },
    { code: "exempt", rate: "0", label_fr: "Exonéré", label_en: "Exempt" },
  ],
  item_vat: { ART1: "exempt" }, supplier_vat: {},
};

describe("lignes d'achat", () => {
  it("article du catalogue, TVA préremplie puis envoyée telle que choisie", async () => {
    const kit = harness({ permissions: ["achats.view", "achats.create"] });
    kit.api.on("GET", ORDERS, json(EMPTY));
    kit.api.on("GET", "/api/v1/purchases/suppliers", json({ ...EMPTY, items: [SUPPLIER] }));
    kit.api.on("GET", "/api/v1/purchases/catalog", json(catalog));
    kit.api.on("POST", ORDERS, json({}, 201));
    render(<OrdersScreen />, { wrapper: kit.wrapper });
    await screen.findByRole("option", { name: "Alpha" });
    fireEvent.change(screen.getByLabelText(fr.achats.supplier), { target: { value: "s1" } });
    await screen.findByRole("option", { name: "ART1 · Câble" });
    fireEvent.change(screen.getByLabelText(fr.achats.item), { target: { value: "ART1" } });
    expect(screen.getByLabelText<HTMLSelectElement>(fr.achats.vat).value).toBe("exempt");
    fireEvent.change(screen.getByLabelText(fr.achats.vat), { target: { value: "standard_16" } });
    fireEvent.change(screen.getByLabelText(fr.achats.quantity), { target: { value: "2" } });
    fireEvent.change(screen.getByLabelText(fr.achats.price), { target: { value: "5" } });
    fireEvent.click(screen.getByRole("button", { name: fr.achats.addOrder }));
    await waitFor(() => { expect(kit.api.callsTo("POST", ORDERS)).toHaveLength(1); });
    expect(kit.api.callsTo("POST", ORDERS)[0]?.body).toMatchObject({ currency: "USD", lines: [{ item_code: "ART1", vat_code: "standard_16", stocked: true }] });
  });

  it("article manquant : message, bouton de création, réception retenue", async () => {
    const kit = harness({ permissions: ["achats.view", "achats.receive", "stock.create"] });
    const order = {
      id: "o1", number: "BC-1", supplier_id: "s1", order_date: "2026-12-29", currency: "USD", status: "CONFIRMED",
      notes: "", total_ht: "5", total_vat: "0", total_ttc: "5", version: 1, updated_at: "2026-12-29T00:00:00Z",
      deleted_at: null,
      lines: [{ line_id: "o1-1", item_code: "ZZ", designation: "Clou", quantity_ordered: "1", quantity_received: "0",
        unit_price_ht: "5", vat_rate: "0", discount_rate: "0", vat_code: "exempt", stocked: true }],
    };
    kit.api.on("GET", ORDERS, json({ ...EMPTY, items: [order] }));
    kit.api.on("GET", "/api/v1/purchases/suppliers", json(EMPTY));
    kit.api.on("GET", "/api/v1/purchases/catalog", json(catalog));
    kit.api.on("POST", "/api/v1/stock/items", json({}, 201));
    render(<OrdersScreen />, { wrapper: kit.wrapper });
    fireEvent.click(await screen.findByRole("button", { name: "Réceptionner BC-1" }));
    const create = await screen.findByRole("button", { name: "Créer l’article ZZ" });
    fireEvent.change(screen.getByLabelText(/Clou/), { target: { value: "1" } });
    expect(screen.getByRole<HTMLButtonElement>("button", { name: fr.achats.saveReceipt }).disabled).toBe(true);
    fireEvent.click(create);
    await waitFor(() => { expect(kit.api.callsTo("POST", "/api/v1/stock/items")).toHaveLength(1); });
  });
});
