// @vitest-environment jsdom
import { cleanup, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import type { components } from "@/api/schema";
import { PaymentsScreen } from "@/features/ventes/payments/PaymentsScreen";
import { fr } from "@/i18n/locales/fr";

import "../../dom-shims";
import { focusCell } from "../../data-table/edit/helpers";
import { json, me, problem } from "../../auth/fake-api";
import { customer, mount, page, payment, unpaid, uuid } from "../screen-kit";

const LIST = "/api/v1/payments";
const CUSTOMERS = "/api/v1/customers";
const UNPAID = "/api/v1/unpaid-invoices";
const text = fr.ventes.payments;

let restore: () => void = () => undefined;
afterEach(() => {
  cleanup();
  restore();
  window.sessionStorage.clear();
  window.localStorage.clear();
});

function setup(items = [payment(1, 1)], overrides: Parameters<typeof me>[0] = {}) {
  const kit = mount(<PaymentsScreen />, overrides);
  restore = () => {
    kit.bench.restore();
  };
  kit.api.on("GET", LIST, () => json(page(items)));
  kit.api.on("GET", CUSTOMERS, () => json(page([customer(1, "Alpha")])));
  kit.api.on("GET", UNPAID, () => json(page([unpaid(1, "USD", "F-USD"), unpaid(2, "CDF", "F-CDF")])));
  return { ...kit, ...kit.view() };
}

const button = (name: string) => screen.getByRole<HTMLButtonElement>("button", { name });

async function fillPayment(amount: string) {
  fireEvent.click(button(text.new));
  const dialog = await screen.findByRole("dialog");
  const box = within(dialog).getByRole("combobox", { name: text.columns.customer });
  fireEvent.change(box, { target: { value: "Al" } });
  await within(dialog).findByRole("option", { name: "Alpha" });
  fireEvent.keyDown(box, { key: "Enter" });
  fireEvent.change(within(dialog).getByLabelText(text.columns.amount), { target: { value: amount } });
  return dialog;
}

const submit = () => {
  fireEvent.click(button(text.form.submit));
};

describe("liste des paiements", () => {
  it("première requête triée par date décroissante ; filtres → paramètres D3", async () => {
    const { requests } = setup();
    await screen.findByText("Alpha");
    expect(requests(LIST)).toHaveLength(1);
    expect(requests(LIST)[0]?.searchParams.get("sort")).toBe("-payment_date");
    fireEvent.change(screen.getByLabelText(text.columns.status), { target: { value: "CANCELLED" } });
    fireEvent.change(screen.getByLabelText(text.from), { target: { value: "2026-12-01" } });
    await waitFor(() => {
      const last = requests(LIST).at(-1)?.searchParams;
      expect(last?.get("filter[status][eq]")).toBe("CANCELLED");
      expect(last?.get("filter[payment_date][gte]")).toBe("2026-12-01");
    });
  });

  it("30 paiements de 30 clients : 3 requêtes de 12 identifiants au plus", async () => {
    const { requests } = setup(Array.from({ length: 30 }, (_, n) => payment(n, n + 1)));
    await waitFor(() => {
      expect(requests(CUSTOMERS)).toHaveLength(3);
    });
    for (const url of requests(CUSTOMERS)) {
      expect((url.searchParams.get("filter[id][in]") ?? "").split(",").length).toBeLessThanOrEqual(12);
    }
  });
});

describe("enregistrer un paiement", () => {
  it("propose les factures de la devise, envoie des chaînes décimales, garde la clé après coupure", async () => {
    const { api, requests } = setup();
    api.on("POST", LIST, () => {
      throw new TypeError("fetch failed");
    });
    await screen.findByText("Alpha");
    const dialog = await fillPayment("1 250,50");
    const allocation = await within(dialog).findByLabelText(/F-USD/);
    expect(within(dialog).queryByLabelText(/F-CDF/)).toBeNull();
    expect(requests(UNPAID)[0]?.searchParams.get("filter[customer_id][eq]")).toBe(uuid(1));
    fireEvent.change(allocation, { target: { value: "100" } });
    submit();
    await within(dialog).findByText(fr.errors.codes.network_error);
    api.on("POST", LIST, () => json(payment(2, 1), 201));
    submit();
    expect(await screen.findByText(text.recorded)).toBeDefined();
    const [first, second] = api.callsTo("POST", LIST);
    const body = second?.body as components["schemas"]["PaymentCreate"];
    expect(body.amount).toBe("1250.50");
    expect(body.allocations).toEqual([{ invoice_id: uuid(2001), amount: "100" }]);
    expect(second?.headers.get("Idempotency-Key")).toBe(first?.headers.get("Idempotency-Key"));
  });

  it("montant illisible : rien n'est envoyé ; refus du serveur : message traduit", async () => {
    const { api } = setup();
    api.on("POST", LIST, () => problem(422, "sales_validation_error"));
    await screen.findByText("Alpha");
    const dialog = await fillPayment("abc");
    submit();
    expect(within(dialog).getByText(fr.dataTable.errors.invalid_decimal)).toBeDefined();
    expect(api.callsTo("POST", LIST)).toHaveLength(0);
    fireEvent.change(within(dialog).getByLabelText(text.columns.amount), { target: { value: "10" } });
    submit();
    expect(await within(dialog).findByText(fr.errors.codes.sales_validation_error)).toBeDefined();
  });
});

describe("droits et annulation", () => {
  it("sans ventes.create ni ventes.admin : aucun bouton d'écriture", async () => {
    setup([payment(1, 1)], { permissions: ["ventes.view"] });
    await screen.findByText("Alpha");
    expect(screen.queryByRole("button", { name: text.new })).toBeNull();
    expect(screen.queryByRole("button", { name: text.cancel })).toBeNull();
  });

  it("lecture seule : enregistrer désactivé", async () => {
    setup([payment(1, 1)], { abonnement: { lecture_seule: true, statut: "suspendu", rappel: null } });
    await screen.findByText("Alpha");
    expect(button(text.new).disabled).toBe(true);
  });

  it("annule avec If-Match après confirmation", async () => {
    const path = `${LIST}/${uuid(1001)}/cancel`;
    const { api, container } = setup([payment(1, 1)], { permissions: ["ventes.view", "ventes.admin"] });
    api.on("POST", path, () => json(payment(1, 1, { status: "CANCELLED" })));
    await screen.findByText("Alpha");
    focusCell(container, 0, 0);
    fireEvent.click(button(text.cancel));
    fireEvent.click(await screen.findByRole("button", { name: fr.ventes.confirm.confirm }));
    await screen.findByText(text.cancelled);
    expect(api.callsTo("POST", path)[0]?.headers.get("If-Match")).toBe('"v2"');
  });
});
