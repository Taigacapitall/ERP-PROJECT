// @vitest-environment jsdom
import { cleanup, fireEvent, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { InvoiceFormDialog } from "@/features/ventes/invoices/form/InvoiceFormDialog";
import { InvoicesScreen } from "@/features/ventes/invoices/InvoicesScreen";
import { fr } from "@/i18n/locales/fr";

import "../../dom-shims";
import { json, me, problem } from "../../auth/fake-api";
import { customer, mount, page, uuid } from "../screen-kit";

const text = fr.ventes.invoiceForm;
const INVOICES = "/api/v1/invoices";
const alpha = customer(1, "Alpha");

let restore: () => void = () => undefined;
afterEach(() => {
  cleanup();
  restore();
  vi.restoreAllMocks();
  window.sessionStorage.clear();
  window.localStorage.clear();
});

function kit(element: React.ReactElement, overrides: Parameters<typeof me>[0] = {}) {
  const mounted = mount(element, overrides);
  restore = () => {
    mounted.bench.restore();
  };
  mounted.api.on("GET", "/api/v1/customers", () => json(page([alpha])));
  mounted.api.on("GET", `/api/v1/customers/${uuid(1)}`, () => json(alpha));
  mounted.api.on("GET", "/api/v1/tax-groups", () =>
    json({ items: [{ code: "A", label: "TVA", vat_rate: "0.16", is_out_of_scope: false }] }),
  );
  mounted.view();
  return mounted;
}

const type = (name: string, value: string) => {
  fireEvent.change(screen.getByLabelText(name), { target: { value } });
};
const press = (name: string) => {
  fireEvent.click(screen.getByRole("button", { name }));
};
const cell = (column: string, line = 1) => `${column}, ligne ${String(line)}`;

async function fillValidDraft() {
  fireEvent.change(screen.getByRole("combobox", { name: text.customer }), { target: { value: "Al" } });
  fireEvent.mouseDown(await screen.findByRole("option", { name: "Alpha" }));
  fireEvent.click(await screen.findByRole("button", { name: /échéance suggérée/ }));
  type(cell(text.line.designation), "Câble");
  type(cell(text.line.unitPrice), "12,50");
}

describe("formulaire de facture", () => {
  it("envoie des chaînes, garde la clé après une coupure et n'envoie qu'une fois", async () => {
    const onCreated = vi.fn();
    const mounted = kit(<InvoiceFormDialog onClose={vi.fn()} onCreated={onCreated} />);
    const answers: (() => Response | Promise<Response>)[] = [
      () => Promise.reject(new TypeError("coupure")),
      () => json({ id: "facture-1" }, 201),
    ];
    mounted.api.on("POST", INVOICES, () => (answers.shift() ?? (() => json({}, 500)))());
    await fillValidDraft();

    press(text.submit);
    press(text.submit); // double clic
    await screen.findByText(fr.errors.codes.network_error);
    expect(mounted.api.callsTo("POST", INVOICES)).toHaveLength(1);
    press(text.submit);
    await waitFor(() => {
      expect(onCreated).toHaveBeenCalledWith("facture-1");
    });

    const [first, second] = mounted.api.callsTo("POST", INVOICES);
    expect(second?.headers.get("Idempotency-Key")).toBe(first?.headers.get("Idempotency-Key"));
    expect(second?.body).toEqual(first?.body);
    expect(first?.body).toMatchObject({
      customer_id: uuid(1),
      currency: "USD",
      lines: [{ designation: "Câble", quantity: "1", unit_price_ht: "12.50", tax_group: "A" }],
    });
  });

  it("relie un 422 au champ et lui donne le focus ; la saisie modifiée change de clé", async () => {
    const mounted = kit(<InvoiceFormDialog onClose={vi.fn()} onCreated={vi.fn()} />);
    mounted.api.on("POST", INVOICES, () =>
      problem(422, "validation_error", { errors: [{ pointer: "/body/lines/0/unit_price_ht", code: "x", message: "y" }] }),
    );
    await fillValidDraft();
    press(text.submit);
    await screen.findByText(text.issue.server);
    await waitFor(() => {
      expect(document.activeElement).toBe(screen.getByLabelText(cell(text.line.unitPrice)));
    });
    type(cell(text.line.unitPrice), "13");
    press(text.submit);
    await waitFor(() => {
      expect(mounted.api.callsTo("POST", INVOICES)).toHaveLength(2);
    });
    const [first, second] = mounted.api.callsTo("POST", INVOICES);
    expect(second?.headers.get("Idempotency-Key")).not.toBe(first?.headers.get("Idempotency-Key"));
  });

  it("clavier et collage : Entrée ajoute une ligne, un bloc de tableur se répartit", async () => {
    kit(<InvoiceFormDialog onClose={vi.fn()} onCreated={vi.fn()} />);
    fireEvent.keyDown(screen.getByLabelText(cell(text.line.designation)), { key: "Enter" });
    await waitFor(() => {
      expect(document.activeElement).toBe(screen.getByLabelText(cell(text.line.designation, 2)));
    });
    fireEvent.paste(screen.getByLabelText(cell(text.line.designation)), {
      clipboardData: { getData: () => "Vis\t10\t0,20\r\nÉcrou\t10\t0,10\r\n" },
    });
    expect(screen.getByLabelText<HTMLInputElement>(cell(text.line.designation, 2)).value).toBe("Écrou");
  });

  it("demande confirmation avant d'abandonner une saisie", () => {
    const onClose = vi.fn();
    kit(<InvoiceFormDialog onClose={onClose} onCreated={vi.fn()} />);
    type(cell(text.line.designation), "x");
    press(fr.ventes.confirm.cancel);
    expect(onClose).not.toHaveBeenCalled();
    press(text.leave.confirm);
    expect(onClose).toHaveBeenCalledOnce();
  });
});

describe("bouton « Nouvelle facture »", () => {
  it.each([
    ["sans permission : absent", ["ventes.view"], false, "absent"],
    ["avec permission : actif", ["ventes.view", "ventes.create"], false, "actif"],
    ["lecture seule : désactivé avec raison", ["ventes.view", "ventes.create"], true, "bloque"],
  ] as const)("%s", (_name, permissions, readOnly, expected) => {
    const mounted = mount(<InvoicesScreen />, {
      permissions: [...permissions],
      ...(readOnly ? { abonnement: { lecture_seule: true } as never } : {}),
    });
    restore = () => {
      mounted.bench.restore();
    };
    mounted.api.on("GET", INVOICES, () => json(page([])));
    mounted.view();
    const button = screen.queryByRole<HTMLButtonElement>("button", { name: text.open });
    if (expected === "absent") expect(button).toBeNull();
    else expect(button?.disabled).toBe(expected === "bloque");
    if (expected === "bloque") expect(screen.getByText(fr.ventes.readOnly.reason)).toBeTruthy();
  });
});
