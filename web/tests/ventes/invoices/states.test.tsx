// @vitest-environment jsdom
import { cleanup, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { createApiClient } from "@/api/client";
import { exportInvoices } from "@/features/ventes/api";
import { InvoiceDetail } from "@/features/ventes/invoices/InvoiceDetail";
import { DISPLAY_STATES } from "@/features/ventes/status";
import { fr } from "@/i18n/locales/fr";

import "../../dom-shims";
import { createFakeApi, json, me, problem } from "../../auth/fake-api";
import { mount, unpaid, uuid } from "../screen-kit";

const id = uuid(2001);
const PATH = `/api/v1/invoices/${id}`;
const SUMMARIES = "/api/v1/invoice-summaries";
const text = fr.ventes.invoices.detail;
const money = (amount: string) => ({ amount, currency: "USD" });
const WRITER = ["ventes.view", "ventes.create", "ventes.confirm"];

let restore: () => void = () => undefined;
afterEach(() => {
  cleanup();
  restore();
  window.sessionStorage.clear();
});

function open(status: "DRAFT" | "VALIDATED", state: string, overrides: Parameters<typeof me>[0] = {}) {
  const noop = () => undefined;
  const kit = mount(<InvoiceDetail invoiceId={id} onClose={noop} onChanged={noop} onDeleted={noop} />, overrides);
  restore = () => {
    kit.bench.restore();
  };
  const invoice = { ...unpaid(1, "USD", "F-1").invoice, status };
  const amounts = { credited: money("0.00"), paid: money("0.00"), net_due: money("116.00"), days_overdue: 0 };
  kit.api.on("GET", PATH, () =>
    json({ invoice, customer_name: "Alpha", ...amounts, label: "", cancelled: false }, 200, { ETag: '"v1"' }),
  );
  kit.api.on("GET", SUMMARIES, () =>
    json({ items: [{ id, customer_id: uuid(1), customer_name: "Alpha", display_state: state, label: "", ...amounts }] }),
  );
  kit.view();
  return kit;
}

describe("états et lecture seule", () => {
  it.each(DISPLAY_STATES)("%s : libellé écrit, jamais la couleur seule", async (state) => {
    open("VALIDATED", state);
    await screen.findByText(fr.ventes.state[state]);
  });

  it("lecture seule : écritures désactivées avec la raison", async () => {
    open("DRAFT", "draft", {
      permissions: WRITER,
      abonnement: { lecture_seule: true } as NonNullable<ReturnType<typeof me>["abonnement"]>,
    });
    await screen.findByText(fr.ventes.readOnly.reason);
    expect(screen.getByRole<HTMLButtonElement>("button", { name: text.issue }).disabled).toBe(true);
    expect(screen.getByRole<HTMLButtonElement>("button", { name: text.delete }).disabled).toBe(true);
  });

  it("après une coupure, le nouvel essai réutilise la même clé", async () => {
    const kit = open("DRAFT", "draft", { permissions: WRITER });
    kit.api.on("POST", `${PATH}/issue`, () => problem(503, "module_unavailable"));
    await screen.findByText(text.pdfDraft);
    const attempt = async (total: number) => {
      fireEvent.click(screen.getByRole("button", { name: text.issue }));
      const top = (await screen.findAllByRole("dialog")).at(-1);
      if (top === undefined) throw new Error("missing");
      fireEvent.click(within(top).getByRole("button", { name: fr.ventes.confirm.confirm }));
      await waitFor(() => {
        expect(kit.api.callsTo("POST", `${PATH}/issue`)).toHaveLength(total);
        expect(screen.getByRole<HTMLButtonElement>("button", { name: text.issue }).disabled).toBe(false);
      });
    };
    await attempt(1);
    await attempt(2);
    const keys = kit.api.callsTo("POST", `${PATH}/issue`).map((call) => call.headers.get("Idempotency-Key"));
    expect(keys[0]).toBe(keys[1]);
  });
});

describe("erreurs d'export", () => {
  it.each([
    [422, "xlsx_too_large", "export_too_many_rows"],
    [503, "xlsx_unavailable", "export_failed"],
  ])("%i %s", async (status, code, expected) => {
    const api = createFakeApi();
    api.on("GET", "/api/v1/invoices/export.xlsx", () => problem(status, code));
    const client = createApiClient({ fetch: api.fetch, baseUrl: "http://localhost" });
    const seen: string[] = [];
    const outcome = await exportInvoices(client, "xlsx", {}, undefined, (error) => {
      seen.push(error.code);
    });
    expect(outcome).toEqual({ ok: false, code: expected });
    expect(seen).toEqual([code]);
  });
});
