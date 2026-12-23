// @vitest-environment jsdom
import { cleanup, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import type { components } from "@/api/schema";
import { CustomersScreen } from "@/features/ventes/customers/CustomersScreen";
import { en } from "@/i18n/locales/en";
import { fr } from "@/i18n/locales/fr";

import "../../dom-shims";
import { focusCell, key, mustEditor, typeInto } from "../../data-table/edit/helpers";
import { json, me, problem } from "../../auth/fake-api";
import { customer, mount, page, uuid } from "../screen-kit";

const LIST = "/api/v1/customers";
const ONE = `${LIST}/${uuid(1)}`;
const text = fr.ventes.customers;

let restore: () => void = () => undefined;
afterEach(() => {
  cleanup();
  restore();
  window.sessionStorage.clear();
  window.localStorage.clear();
});

async function open(overrides: Parameters<typeof me>[0] = {}) {
  const kit = mount(<CustomersScreen />, overrides);
  restore = () => {
    kit.bench.restore();
  };
  kit.api.on("GET", LIST, () => json(page([customer(1, "Alpha")])));
  const view = kit.view();
  await screen.findByText("Alpha");
  return { ...kit, ...view };
}

const updated = (name: string): components["schemas"]["CustomerOut"] => {
  const item = customer(1, name);
  return {
    partner: item.partner,
    contacts: item.contacts,
    payment_terms: item.payment_terms,
    preferred_currency: item.preferred_currency,
    is_active: item.is_active,
  };
};

async function rename(container: HTMLElement, value: string) {
  focusCell(container, 0, 0);
  await key("F2");
  await typeInto(mustEditor(container), value);
  await key("Enter");
}

const button = (name: string) => screen.getByRole<HTMLButtonElement>("button", { name });
const submit = () => {
  fireEvent.click(button(text.form.submit));
};

async function openDialog(name: string) {
  fireEvent.click(button(text.new));
  const dialog = await screen.findByRole("dialog");
  fireEvent.change(within(dialog).getByLabelText(text.columns.name), { target: { value: name } });
  return dialog;
}

describe("liste des clients", () => {
  it("une seule première requête, triée par nom", async () => {
    const { requests } = await open();
    expect(requests(LIST)).toHaveLength(1);
    expect(requests(LIST)[0]?.searchParams.get("sort")).toBe("name");
  });

  it("recherche et état → paramètres D3", async () => {
    const { requests } = await open();
    fireEvent.change(screen.getByLabelText(text.search), { target: { value: "al" } });
    fireEvent.change(screen.getByLabelText(text.columns.active), { target: { value: "false" } });
    await waitFor(() => {
      const last = requests(LIST).at(-1)?.searchParams;
      expect(last?.get("filter[name][contains]")).toBe("al");
      expect(last?.get("filter[is_active][eq]")).toBe("false");
    });
  });

  it("changement d'entreprise : aucune ligne de l'ancienne", async () => {
    const { api, session, rerender } = await open();
    api.on("GET", LIST, () => json(page([customer(2, "Beta")])));
    session.me = me({ entreprise: { id: "c2", slug: "beta", nom: "Beta Services", statut: "active" } });
    rerender(<CustomersScreen />);
    await screen.findByText("Beta");
    expect(screen.queryByText("Alpha")).toBeNull();
  });

  it("anglais : même écran", async () => {
    const kit = mount(<CustomersScreen />);
    restore = () => {
      kit.bench.restore();
    };
    kit.api.on("GET", LIST, () => json(page([])));
    const { createI18n } = await import("@/i18n");
    const { I18nextProvider } = await import("react-i18next");
    const { render } = await import("@testing-library/react");
    const Wrapper = kit.wrapper;
    render(
      <Wrapper>
        <I18nextProvider i18n={createI18n("en")}>
          <CustomersScreen />
        </I18nextProvider>
      </Wrapper>,
    );
    expect(await screen.findByText(en.ventes.customers.empty.title)).toBeDefined();
    expect(screen.getAllByRole("button", { name: en.ventes.customers.new }).length).toBeGreaterThan(0);
  });
});

describe("édition en ligne", () => {
  it("un PATCH avec If-Match ; la ligne est à jour", async () => {
    const { api, container } = await open();
    api.on("PATCH", ONE, () => json(updated("Alpha SARL"), 200, { ETag: '"v4"' }));
    await rename(container, "Alpha SARL");
    await screen.findByText("Alpha SARL");
    const calls = api.callsTo("PATCH", ONE);
    expect(calls).toHaveLength(1);
    expect(calls[0]?.headers.get("If-Match")).toBe('"v3"');
    expect(calls[0]?.body).toMatchObject({ name: "Alpha SARL", nif: null });
  });

  it("412 : modifié ailleurs, saisie conservée, aucun écrasement", async () => {
    const { api, container } = await open();
    api.on("PATCH", ONE, () => problem(412, "version_conflict"));
    await rename(container, "Autre");
    expect(await screen.findByText(fr.dataTable.edit.problem.stale)).toBeDefined();
    expect(mustEditor(container).value).toBe("Autre");
    expect(screen.getByText(text.stale)).toBeDefined();
    expect(api.callsTo("PATCH", ONE)).toHaveLength(1);
  });

  it("422 : message traduit, jamais le détail technique", async () => {
    const { api, container } = await open();
    api.on("PATCH", ONE, () => problem(422, "sales_validation_error", { errors: [{ pointer: "/name", code: "x", message: "brut" }] }));
    await rename(container, "Autre");
    expect(await screen.findByText(fr.errors.codes.sales_validation_error)).toBeDefined();
    expect(screen.queryByText("Détail technique")).toBeNull();
  });

  it("réseau : la saisie est conservée", async () => {
    const { api, container } = await open();
    api.on("PATCH", ONE, () => {
      throw new TypeError("fetch failed");
    });
    await rename(container, "Autre");
    await waitFor(() => {
      expect(mustEditor(container).value).toBe("Autre");
    });
  });
});

describe("création", () => {
  it("même clé et même id après une coupure ; nouveaux après un succès", async () => {
    const { api } = await open();
    api.on("POST", LIST, () => {
      throw new TypeError("fetch failed");
    });
    await openDialog("Gamma");
    submit();
    await screen.findByText(fr.errors.codes.network_error);
    api.on("POST", LIST, () => json(updated("Gamma"), 201));
    submit();
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).toBeNull();
    });
    await openDialog("Gamma");
    submit();
    await waitFor(() => {
      expect(api.callsTo("POST", LIST)).toHaveLength(3);
    });
    const [first, second, third] = api.callsTo("POST", LIST);
    const sent = (call: typeof first) => (call?.body as components["schemas"]["CustomerCreate"]).id;
    expect(first?.headers.get("Idempotency-Key")).toBeTruthy();
    expect(second?.headers.get("Idempotency-Key")).toBe(first?.headers.get("Idempotency-Key"));
    expect(sent(second)).toBe(sent(first));
    expect(third?.headers.get("Idempotency-Key")).not.toBe(first?.headers.get("Idempotency-Key"));
    expect(sent(third)).not.toBe(sent(first));
  });

  it("double-clic : une seule requête", async () => {
    const { api } = await open();
    api.on("POST", LIST, () => new Promise<Response>(() => undefined));
    await openDialog("Gamma");
    submit();
    submit();
    await waitFor(() => {
      expect(api.callsTo("POST", LIST)).toHaveLength(1);
    });
  });

  it("Échap ferme la boîte et rend le focus au bouton", async () => {
    await open();
    const opener = button(text.new);
    opener.focus();
    fireEvent.click(opener);
    fireEvent.keyDown(await screen.findByRole("dialog"), { key: "Escape" });
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).toBeNull();
    });
    expect(document.activeElement).toBe(opener);
  });
});

describe("droits", () => {
  it("lecture seule : bouton désactivé avec la raison, édition refusée", async () => {
    const { container } = await open({ abonnement: { lecture_seule: true, statut: "suspendu", rappel: null } });
    expect(button(text.new).disabled).toBe(true);
    expect(screen.getByText(fr.ventes.readOnly.reason)).toBeDefined();
    focusCell(container, 0, 0);
    await key("F2");
    expect(screen.getByText(fr.dataTable.edit.notice.editing_disabled)).toBeDefined();
  });

  it("sans ventes.create : pas de bouton ; sans ventes.admin : pas de désactivation", async () => {
    await open({ permissions: ["ventes.view"] });
    expect(screen.queryByRole("button", { name: text.new })).toBeNull();
    expect(screen.queryByRole("button", { name: text.deactivate })).toBeNull();
  });

  it("ventes.admin : désactive la ligne choisie avec If-Match, après confirmation", async () => {
    const { api, container } = await open({ permissions: ["ventes.view", "ventes.admin"] });
    api.on("POST", `${ONE}/deactivate`, () => json({ ...updated("Alpha"), is_active: false }, 200, { ETag: '"v4"' }));
    focusCell(container, 0, 0);
    fireEvent.click(button(text.deactivate));
    fireEvent.click(await screen.findByRole("button", { name: fr.ventes.confirm.confirm }));
    await screen.findByText(text.deactivated.replace("{{name}}", "Alpha"));
    expect(api.callsTo("POST", `${ONE}/deactivate`)[0]?.headers.get("If-Match")).toBe('"v3"');
    expect(button(text.reactivate)).toBeDefined();
  });
});
