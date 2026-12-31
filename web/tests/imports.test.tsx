// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ReactNode } from "react";
import { MemoryRouter } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import { NavList } from "@/app/shell/NavList";
import { ImportsScreen } from "@/features/imports/ImportsScreen";

import { json, problem, type FakeApi, type Me } from "./auth/fake-api";
import { harness } from "./ventes/harness";

afterEach(cleanup);

const BASE = "/api/v1/imports";
const RIGHTS = ["plateforme.import", "stock.view", "stock.create"];
const both = (fr: string, en = fr) => ({ fr, en });

const templates = {
  templates: [
    {
      id: "articles",
      label: both("Articles", "Items"),
      version: 1,
      fields: [
        { key: "code", label: both("Code"), required: true, type: "text", max_length: 40, aliases: [] },
        { key: "name", label: both("Nom", "Name"), required: true, type: "text", max_length: 80, aliases: [] },
      ],
    },
  ],
};

const counts = { total: 2, create: 1, update: 0, skip: 0, reject: 1, with_warnings: 0, blank_lines: 0 };
const batch = (state: string, extra: object = {}) => ({
  id: "b1",
  template: "articles",
  mode: "add_only",
  format: "csv",
  state,
  counts,
  created_at: "2026-12-30T10:00:00Z",
  expires_at: "2026-12-31T10:00:00Z",
  file_fingerprint: "x",
  file_warnings: [],
  mapping: [],
  ...extra,
});
const progress = (state: string, done: number, conflict: number) => ({
  id: "b1", state, total: 2, processed: done + conflict, done, conflict, failed: 0,
  requested_at: null, started_at: null, finished_at: null, stop_code: null, stop_message: null,
});
const lines = {
  items: [
    {
      line: 3, code: "A2", name: "", action: "reject", existing_id: null, values: {}, contacts: [], differences: [],
      problems: [{ code: "required", field: "name", severity: "error" }],
    },
  ],
  next_after: null,
};

function open(path: string, permissions: Me["permissions"] = RIGHTS, prepare: (api: FakeApi) => void = () => undefined) {
  const context = harness({ permissions });
  context.api.on("GET", `${BASE}/templates`, json(templates));
  context.api.on("GET", `${BASE}/batches`, json({ batches: [] }));
  prepare(context.api);
  const Wrapper = context.wrapper;
  const wrapper = ({ children }: { readonly children: ReactNode }) => (
    <Wrapper>
      <MemoryRouter initialEntries={[path]}>{children}</MemoryRouter>
    </Wrapper>
  );
  render(<ImportsScreen />, { wrapper });
  return context;
}

const openBatch = (state: string, permissions = RIGHTS, prepare: (api: FakeApi) => void = () => undefined) =>
  open("/imports?lot=b1", permissions, (api) => {
    api.on("GET", `${BASE}/batches/b1`, json(batch(state)));
    api.on("GET", `${BASE}/batches/b1/lines`, json(lines));
    api.on("GET", `${BASE}/batches/b1/results`, json({ items: [], next_after: null }));
    prepare(api);
  });

describe("écran d'import", () => {
  it("droits insuffisants : un message, aucune requête", () => {
    const { api } = open("/imports", ["stock.view"]);
    expect(screen.getByText(/Vous n’avez pas le droit d’importer/)).toBeTruthy();
    expect(api.calls).toHaveLength(0);
  });

  it("état vide et aucun modèle consultable", async () => {
    open("/imports", ["plateforme.import"]);
    expect(await screen.findByText("Aucun import récent.")).toBeTruthy();
    expect(screen.getByText(/n’accepte d’import/)).toBeTruthy();
  });

  it("erreur de chargement avec « Réessayer »", async () => {
    open("/imports", RIGHTS, (api) => {
      api.on("GET", `${BASE}/templates`, problem(403, "permission_denied"));
    });
    expect(await screen.findByRole("button", { name: "Réessayer" })).toBeTruthy();
    expect(screen.getByRole("alert")).toBeTruthy();
  });

  it("téléversement puis correspondance : l'aperçu attend les champs obligatoires", async () => {
    const field = (name: string, column: number | null) => ({ field: name, required: true, column, header: null, source: "auto" });
    const { api } = open("/imports", RIGHTS, (fake) => {
      fake.on("POST", `${BASE}/inspect`, json({ format: "csv", warnings: [], sheets: [{ headers: ["code", "libellé"], columns: 2, data_rows: 2, empty: false, name: "s" }] }));
      fake.on("POST", `${BASE}/mapping`, json({ template: "articles", complete: false, fields: [field("code", 0), field("name", null)], missing_required: ["name"], ambiguous: [], unmatched: [] }));
    });
    const input = await screen.findByLabelText("Fichier à importer (Excel ou CSV)");
    fireEvent.change(input, { target: { files: [new File(["code\nA1"], "a.csv")] } });
    expect(await screen.findByText("Champs obligatoires sans colonne : Nom.")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Préparer l’aperçu" }).hasAttribute("disabled")).toBe(true);
    fireEvent.change(screen.getByRole("combobox", { name: "Colonne pour Nom" }), { target: { value: "0" } });
    await waitFor(() => {
      expect(api.callsTo("POST", `${BASE}/mapping`).at(-1)?.body).toMatchObject({ choices: { code: null, name: 0 } });
    });
  });

  it("aperçu : erreurs visibles, import seulement après confirmation", async () => {
    const { api } = openBatch("ready", RIGHTS, (fake) => {
      fake.on("POST", `${BASE}/batches/b1/confirm`, json(progress("running", 0, 0)));
    });
    expect(await screen.findByText("Erreur : Nom : champ obligatoire vide")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Importer les lignes (1)" }));
    expect(api.callsTo("POST", `${BASE}/batches/b1/confirm`)).toHaveLength(0);
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Confirmer" }));
    await waitFor(() => {
      expect(api.callsTo("POST", `${BASE}/batches/b1/confirm`)).toHaveLength(1);
    });
  });

  it("sans droit de création : la confirmation est désactivée et expliquée", async () => {
    openBatch("ready", ["plateforme.import", "stock.view"]);
    const button = await screen.findByRole("button", { name: "Importer les lignes (1)" });
    expect(button.hasAttribute("disabled")).toBe(true);
    expect(screen.getByText(/la confirmation est impossible/)).toBeTruthy();
  });

  it("hors ligne : les actions sont désactivées", async () => {
    const online = vi.spyOn(navigator, "onLine", "get").mockReturnValue(false);
    openBatch("ready");
    const button = await screen.findByRole("button", { name: "Importer les lignes (1)" });
    expect(button.hasAttribute("disabled")).toBe(true);
    expect(screen.getByText(/Connexion perdue/)).toBeTruthy();
    online.mockRestore();
  });

  it.each([
    ["expired", /a expiré/],
    ["cancelled", /Ce lot a été annulé/],
  ])("lot %s", async (state, text) => {
    openBatch(state);
    expect(await screen.findByText(text)).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Importer les lignes/ })).toBeNull();
  });

  it("lot partiel : reprise", async () => {
    const { api } = openBatch("partial", RIGHTS, (fake) => {
      fake.on("GET", `${BASE}/batches/b1/progress`, json(progress("partial", 1, 1)));
      fake.on("POST", `${BASE}/batches/b1/confirm`, json(progress("running", 1, 1)));
    });
    fireEvent.click(await screen.findByRole("button", { name: "Reprendre les lignes non importées" }));
    await waitFor(() => {
      expect(api.callsTo("POST", `${BASE}/batches/b1/confirm`)).toHaveLength(1);
    });
  });

  it("import en cours : aucune relecture automatique, « Actualiser » relit", async () => {
    const { api } = openBatch("running", RIGHTS, (fake) => {
      fake.on("GET", `${BASE}/batches/b1/progress`, json(progress("running", 1, 0)));
    });
    const refresh = await screen.findByRole("button", { name: "Actualiser l’avancement" });
    expect(api.callsTo("GET", `${BASE}/batches/b1/progress`)).toHaveLength(1);
    fireEvent.click(refresh);
    await waitFor(() => {
      expect(api.callsTo("GET", `${BASE}/batches/b1/progress`)).toHaveLength(2);
    });
  });

  it.each([
    [["plateforme.import"], 1],
    [["stock.view"], 0],
  ])("entrée de navigation selon les droits : %s", (permissions, expected) => {
    const context = harness({ permissions });
    const Wrapper = context.wrapper;
    render(
      <Wrapper>
        <MemoryRouter>
          <NavList companySlug="acme" implemented={new Set(["/imports"])} />
        </MemoryRouter>
      </Wrapper>,
    );
    expect(screen.queryAllByRole("link", { name: "Importer des données" })).toHaveLength(expected);
  });
});
