// @vitest-environment jsdom
import { cleanup, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { components } from "@/api/schema";
import { InvoiceDetail } from "@/features/ventes/invoices/InvoiceDetail";
import { InvoicesScreen } from "@/features/ventes/invoices/InvoicesScreen";
import { UnpaidScreen } from "@/features/ventes/unpaid/UnpaidScreen";
import { fr } from "@/i18n/locales/fr";

import "../../dom-shims";
import { json, me, problem } from "../../auth/fake-api";
import { mount, page, unpaid, uuid } from "../screen-kit";

type Schemas = components["schemas"];
type Display = Schemas["InvoiceSummaryOut"]["display_state"];

const LIST = "/api/v1/invoices";
const SUMMARIES = "/api/v1/invoice-summaries";
const UNPAID = "/api/v1/unpaid-invoices";
const text = fr.ventes.invoices;
const WRITER = ["ventes.view", "ventes.create", "ventes.confirm"];
const money = (amount: string) => ({ amount, currency: "USD" });

let restore: () => void = () => undefined;
afterEach(() => {
  cleanup();
  restore();
  vi.restoreAllMocks();
  window.sessionStorage.clear();
  window.localStorage.clear();
});

const id = (n: number) => uuid(2000 + n);
const invoice = (n: number, status: Schemas["InvoiceOut"]["status"] = "VALIDATED") => ({
  ...unpaid(n, "USD", `F-${String(n)}`).invoice,
  status,
  ...(status === "DRAFT" ? { number: null } : {}),
});
const listItem = (n: number, status?: Schemas["InvoiceOut"]["status"]) => ({
  ...invoice(n, status),
  version: 1,
  etag: '"v1"',
  updated_at: "2026-12-01T10:00:00Z",
});
const summary = (n: number, state: Display) => ({
  id: id(n),
  customer_id: uuid(1),
  customer_name: "Alpha",
  display_state: state,
  label: state,
  credited: money("0.00"),
  paid: money("0.00"),
  net_due: money("116.00"),
  days_overdue: 0,
});
const view = (n: number, status: Schemas["InvoiceOut"]["status"]) => ({
  invoice: invoice(n, status),
  customer_name: "Alpha",
  credited: money("0.00"),
  paid: money("0.00"),
  net_due: money("116.00"),
  days_overdue: 0,
  label: "",
  cancelled: false,
});
const button = (name: string) => screen.getByRole<HTMLButtonElement>("button", { name });

function screenKit(element = <InvoicesScreen />, overrides: Parameters<typeof me>[0] = {}) {
  const kit = mount(element, overrides);
  restore = () => {
    kit.bench.restore();
  };
  return kit;
}

describe("liste des factures", () => {
  it("tri par date décroissante ; client et état viennent des résumés", async () => {
    const kit = screenKit();
    kit.api.on("GET", LIST, () => json(page([listItem(1)])));
    kit.api.on("GET", SUMMARIES, () => json({ items: [summary(1, "overdue")] }));
    kit.view();
    await screen.findByText("Alpha");
    expect(screen.getByText(fr.ventes.state.overdue)).toBeTruthy();
    expect(kit.requests(LIST)[0]?.searchParams.get("sort")).toBe("-invoice_date");
  });

  it("60 lignes : résumés par lots de 50 au plus", async () => {
    const kit = screenKit();
    kit.api.on("GET", LIST, () => json(page(Array.from({ length: 60 }, (_, n) => listItem(n + 1)))));
    kit.api.on("GET", SUMMARIES, () => json({ items: [] }));
    kit.view();
    await waitFor(() => {
      expect(kit.requests(SUMMARIES)).toHaveLength(2);
    });
    for (const url of kit.requests(SUMMARIES)) expect(url.searchParams.getAll("id").length).toBeLessThanOrEqual(50);
  });

  it("échec des résumés : annoncé, avec nouvel essai", async () => {
    const kit = screenKit();
    kit.api.on("GET", LIST, () => json(page([listItem(1)])));
    kit.api.on("GET", SUMMARIES, () => problem(500, "internal_error"));
    kit.view();
    await screen.findByText(text.summary.failed);
    kit.api.on("GET", SUMMARIES, () => json({ items: [summary(1, "issued")] }));
    fireEvent.click(button(fr.ventes.list.retry));
    await screen.findByText("Alpha");
  });
});

describe("détail d'une facture", () => {
  const detail = (status: Schemas["InvoiceOut"]["status"], overrides: Parameters<typeof me>[0]) => {
    const noop = () => undefined;
    const kit = screenKit(<InvoiceDetail invoiceId={id(1)} onClose={noop} onChanged={noop} onDeleted={noop} />, overrides);
    kit.api.on("GET", `${LIST}/${id(1)}`, () => json(view(1, status), 200, { ETag: '"v4"' }));
    kit.api.on("GET", SUMMARIES, () => json({ items: [summary(1, status === "DRAFT" ? "draft" : "issued")] }));
    kit.view();
    return kit;
  };
  const confirm = async () => {
    const dialogs = await screen.findAllByRole("dialog");
    const top = dialogs.at(-1);
    if (top === undefined) throw new Error("missing");
    const ok = within(top).getByRole("button", { name: fr.ventes.confirm.confirm });
    fireEvent.click(ok);
    fireEvent.click(ok);
  };

  it("brouillon : PDF désactivé ; émission sans If-Match, une seule requête", async () => {
    const kit = detail("DRAFT", { permissions: WRITER });
    kit.api.on("POST", `${LIST}/${id(1)}/issue`, () => json(invoice(1)));
    await screen.findByText(text.detail.pdfDraft);
    expect(button(text.detail.pdf).disabled).toBe(true);
    fireEvent.click(button(text.detail.issue));
    await confirm();
    await screen.findByText(text.detail.issued);
    const calls = kit.api.callsTo("POST", `${LIST}/${id(1)}/issue`);
    expect(calls).toHaveLength(1);
    expect(calls[0]?.headers.get("If-Match")).toBeNull();
    expect(calls[0]?.headers.get("Idempotency-Key")).toBeTruthy();
  });

  it("suppression avec If-Match ; 412 annoncé", async () => {
    const kit = detail("DRAFT", { permissions: WRITER });
    kit.api.on("DELETE", `${LIST}/${id(1)}`, () => problem(412, "version_conflict"));
    await screen.findByText(text.detail.pdfDraft);
    fireEvent.click(button(text.detail.delete));
    await confirm();
    await screen.findByText(fr.errors.codes.version_conflict);
    expect(kit.api.callsTo("DELETE", `${LIST}/${id(1)}`)[0]?.headers.get("If-Match")).toBe('"v4"');
  });

  it("sans permission : aucun bouton d'écriture", async () => {
    detail("DRAFT", { permissions: ["ventes.view"] });
    await screen.findByText(text.detail.pdfDraft);
    expect(screen.queryByRole("button", { name: text.detail.issue })).toBeNull();
    expect(screen.queryByRole("button", { name: text.detail.delete })).toBeNull();
  });

  it("PDF : blob téléchargé puis URL révoquée", async () => {
    URL.createObjectURL = vi.fn(() => "blob:x");
    const revoke = vi.fn();
    URL.revokeObjectURL = revoke;
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => undefined);
    const kit = detail("VALIDATED", {});
    kit.api.on("GET", `${LIST}/${id(1)}/pdf`, () => new Response("pdf", { headers: { "Content-Type": "application/pdf" } }));
    await screen.findByText("F-1");
    fireEvent.click(button(text.detail.pdf));
    await waitFor(() => {
      expect(revoke).toHaveBeenCalledWith("blob:x");
    });
  });
});

describe("impayés", () => {
  it("filtres calculés overdue et as_of ; aucun résumé demandé", async () => {
    const kit = screenKit(<UnpaidScreen />);
    kit.api.on("GET", UNPAID, () => json(page([unpaid(1, "USD", "F-1")])));
    kit.view();
    await screen.findByText("Alpha");
    fireEvent.click(button(fr.ventes.unpaid.overdueOnly));
    fireEvent.change(screen.getByLabelText(fr.ventes.unpaid.asOf), { target: { value: "2026-12-31" } });
    await waitFor(() => {
      const last = kit.requests(UNPAID).at(-1)?.searchParams;
      expect(last?.get("filter[overdue][eq]")).toBe("true");
      expect(last?.get("filter[as_of][eq]")).toBe("2026-12-31");
    });
    expect(kit.requests(UNPAID)[0]?.searchParams.get("sort")).toBe("due_date");
    expect(kit.requests(SUMMARIES)).toHaveLength(0);
  });
});
