// @vitest-environment jsdom
import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { QueryChange } from "@/components/data-table/grid/types";
import { MAX_VIEWS_PER_TABLE, VIEW_SCHEMA_VERSION } from "@/components/data-table/views/types";

import { useGridEnvironment } from "../grid/harness";
import { ACME, grid, headers, makeStore, mount, openMenu, rowCount, settle, status, toggleItem } from "../managed-harness";
import { must } from "../must";

useGridEnvironment();

const VIEWS_KEY = "vorpal.table.views.v1:acme:u1:customers";
const KOLWEZI = [{ columnId: "city", op: "eq", value: "Kolwezi" }] as const;

async function saveView(name: string): Promise<HTMLElement> {
  const menu = await openMenu("Vues");
  fireEvent.click(within(menu).getByRole("menuitem", { name: "Enregistrer la vue actuelle…" }));
  const dialog = await screen.findByRole("dialog");
  fireEvent.change(within(dialog).getByLabelText("Nom de la vue"), { target: { value: name } });
  fireEvent.click(within(dialog).getByRole("button", { name: "Enregistrer" }));
  await settle();
  return dialog;
}

async function openManage(): Promise<HTMLElement> {
  const menu = await openMenu("Vues");
  fireEvent.click(within(menu).getByRole("menuitem", { name: "Gérer les vues…" }));
  return screen.findByRole("dialog");
}

const storedDocument = (area: { readonly data: Map<string, string> }) => JSON.parse(must(area.data.get(VIEWS_KEY))) as { v: number; views: { name: string; filters: unknown[]; layout: Record<string, unknown> }[]; defaultId: string | null };

describe("5. vues : créer, appliquer, renommer, écraser, défaut, supprimer", () => {
  it("enregistre la vue courante (colonnes, tri, filtres), la liste, puis la ré-applique après des changements", async () => {
    const { store, session } = makeStore();
    const onQueryChange = vi.fn<(change: QueryChange) => void>();
    await mount({ store, onQueryChange, defaultFilters: KOLWEZI });
    const columns = await openMenu("Colonnes");
    await toggleItem(columns, "Ville");
    fireEvent.keyDown(columns, { key: "Escape" });
    await settle();
    await saveView("  Kolwezi  actifs ");
    expect(status()).toContain("Vue enregistrée : Kolwezi actifs.");
    expect(storedDocument(session).views[0]).toMatchObject({ name: "Kolwezi actifs", filters: KOLWEZI, layout: { city: { hidden: true } } });

    // On change tout : colonne réaffichée, filtre effacé.
    const columnsAgain = await openMenu("Colonnes");
    await toggleItem(columnsAgain, "Ville");
    fireEvent.keyDown(columnsAgain, { key: "Escape" });
    await settle();
    fireEvent.click(screen.getByRole("button", { name: /Effacer le filtre : Ville/ }));
    await settle();
    expect(rowCount()).toBe(6);
    expect(headers()).toContain("Ville");

    const menu = await openMenu("Vues");
    fireEvent.click(within(menu).getByRole("menuitem", { name: "Kolwezi actifs" }));
    await settle();
    expect(rowCount()).toBe(2);
    expect(headers()).not.toContain("Ville");
    expect(status()).toContain("Vue appliquée : Kolwezi actifs.");
    expect(onQueryChange.mock.lastCall?.[0].filters).toEqual(KOLWEZI);
  });

  it("refuse un nom vide, un doublon et un nom trop long, avec le message traduit dans le dialogue", async () => {
    await mount();
    let dialog = await saveView("   ");
    expect(within(dialog).getByRole("alert").textContent).toBe("Donnez un nom à la vue.");
    expect(within(dialog).getByLabelText("Nom de la vue").getAttribute("aria-invalid")).toBe("true");
    fireEvent.change(within(dialog).getByLabelText("Nom de la vue"), { target: { value: "Ma vue" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Enregistrer" }));
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).toBeNull();
    });
    dialog = await saveView("MA VUE");
    expect(within(dialog).getByRole("alert").textContent).toBe("Une vue porte déjà ce nom.");
    fireEvent.change(within(dialog).getByLabelText("Nom de la vue"), { target: { value: "x".repeat(61) } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Enregistrer" }));
    expect(within(dialog).getByRole("alert").textContent).toBe("Ce nom est trop long.");
  });

  it("le dialogue d'enregistrement dit que la vue est effacée à la déconnexion ; le focus revient au bouton « Vues »", async () => {
    await mount();
    const trigger = screen.getByRole("button", { name: "Vues" });
    const dialog = await saveView("");
    expect(dialog.textContent).toContain("elle est effacée à la déconnexion");
    fireEvent.click(within(dialog).getByRole("button", { name: "Annuler" }));
    await waitFor(() => {
      expect(document.activeElement).toBe(trigger);
    });
  });

  it("gère : renommer, remplacer par l'état actuel, définir par défaut, supprimer avec confirmation", async () => {
    const { store, session } = makeStore();
    await mount({ store });
    await saveView("Alpha");
    const dialog = await openManage();
    expect(dialog.textContent).toContain("Vues : 1 sur 20");

    fireEvent.click(within(dialog).getByRole("button", { name: "Renommer" }));
    fireEvent.change(within(dialog).getByLabelText("Nouveau nom de la vue Alpha"), { target: { value: "Beta" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Valider le nom" }));
    await settle();
    expect(storedDocument(session).views[0]?.name).toBe("Beta");

    fireEvent.click(within(dialog).getByRole("button", { name: "Définir par défaut" }));
    await settle();
    expect(storedDocument(session).defaultId).not.toBeNull();
    expect(dialog.textContent).toContain("(par défaut)");
    expect(status()).toContain("Vue par défaut : Beta.");

    const columns = await (async () => {
      fireEvent.keyDown(dialog, { key: "Escape" });
      await waitFor(() => {
        expect(screen.queryByRole("dialog")).toBeNull();
      });
      const menu = await openMenu("Colonnes");
      await toggleItem(menu, "Ville");
      fireEvent.keyDown(menu, { key: "Escape" });
      await settle();
      return openManage();
    })();
    fireEvent.click(within(columns).getByRole("button", { name: "Remplacer par la vue actuelle" }));
    await settle();
    expect(storedDocument(session).views[0]?.layout).toEqual({ city: { hidden: true } });

    fireEvent.click(within(columns).getByRole("button", { name: "Supprimer" }));
    expect(storedDocument(session).views).toHaveLength(1); // rien n'est supprimé avant la confirmation
    fireEvent.click(within(columns).getByRole("button", { name: "Confirmer la suppression" }));
    await settle();
    expect(storedDocument(session)).toMatchObject({ views: [], defaultId: null });
  });

  it("plafond : à 20 vues, « Enregistrer » est grisé", async () => {
    const { store, session } = makeStore();
    session.data.set(
      VIEWS_KEY,
      JSON.stringify({ v: VIEW_SCHEMA_VERSION, views: Array.from({ length: MAX_VIEWS_PER_TABLE }, (_, n) => ({ id: `v${String(n)}`, name: `Vue ${String(n)}`, layout: {}, sort: [], filters: [] })), defaultId: null }),
    );
    await mount({ store });
    const menu = await openMenu("Vues");
    expect(within(menu).getByRole("menuitem", { name: "Enregistrer la vue actuelle…" }).getAttribute("aria-disabled")).toBe("true");
  });
});

describe("8. la vue par défaut est appliquée avant la première requête", () => {
  const seed = (session: { readonly data: Map<string, string> }) =>
    session.data.set(
      VIEWS_KEY,
      JSON.stringify({
        v: VIEW_SCHEMA_VERSION,
        views: [{ id: "d1", name: "Mes Kolwezi", layout: { since: { hidden: true } }, sort: [{ columnId: "name", direction: "desc" }], filters: KOLWEZI }],
        defaultId: "d1",
      }),
    );
  const serverFields = [
    { name: "city", kind: "string", ops: ["eq"], sortable: true },
    { name: "name", kind: "string", ops: ["eq", "contains"], sortable: true },
  ] as const;

  it("mode serveur : un seul appel, déjà avec la vue par défaut ; la grille s'ouvre avec sa mise en page", async () => {
    const { store, session } = makeStore();
    seed(session);
    const fetchPage = vi.fn<(params: unknown) => void>();
    await mount({ store, mode: "server", serverFields, onQueryChange: (change) => { fetchPage(change.params); } });
    expect(fetchPage).toHaveBeenCalledTimes(1);
    expect(fetchPage).toHaveBeenCalledWith([["sort", "-name"], ["filter[city]", "Kolwezi"]]);
    expect(headers()).not.toContain("Depuis");
    expect(screen.getByText("Filtres actifs (1)")).toBeDefined();
    expect(grid().querySelector('[aria-sort="descending"]')?.textContent).toContain("Nom");
  });

  it("aucun appel avant la fin de la lecture du stockage ; sans vue par défaut, les réglages de l'écran servent", async () => {
    const onQueryChange = vi.fn<(change: QueryChange) => void>();
    const { store } = makeStore();
    let release: () => void = () => undefined;
    const slow = { ...store, loadViews: async (scope: Parameters<typeof store.loadViews>[0]) => { await new Promise<void>((resolve) => { release = resolve; }); return store.loadViews(scope); } };
    const view = await mount({ store: slow, mode: "server", serverFields, onQueryChange, defaultSort: [{ columnId: "city", direction: "asc" }] });
    expect(onQueryChange).not.toHaveBeenCalled();
    expect(screen.getByRole("status").textContent).toBe("Chargement de la mise en page…");
    release();
    await settle();
    await settle();
    expect(onQueryChange).toHaveBeenCalledTimes(1);
    expect(must(onQueryChange.mock.calls[0])[0].params).toEqual([["sort", "city"]]);
    view.unmount();
  });

  it("mode local : la vue par défaut filtre dès le premier affichage", async () => {
    const { store, session } = makeStore();
    seed(session);
    await mount({ store });
    expect(rowCount()).toBe(2);
  });

  it("changer la vue ensuite émet UNE requête de plus, jamais deux", async () => {
    const { store, session } = makeStore();
    seed(session);
    const onQueryChange = vi.fn<(change: QueryChange) => void>();
    await mount({ store, mode: "server", serverFields, onQueryChange });
    await saveView("Autre");
    const menu = await openMenu("Vues");
    fireEvent.click(within(menu).getByRole("menuitem", { name: /^Autre/ }));
    await settle();
    expect(onQueryChange).toHaveBeenCalledTimes(2);
  });
});

describe("6. vues : données illisibles ou périmées, signalées sans bloquer", () => {
  it("JSON corrompu : la table s'ouvre, un message le dit", async () => {
    const { store, session } = makeStore();
    session.data.set(VIEWS_KEY, "{pas du json");
    await mount({ store });
    expect(headers()).toHaveLength(6);
    expect(status()).toContain("Des données enregistrées étaient illisibles et ont été ignorées.");
  });

  it("version inconnue : ignorée et signalée", async () => {
    const { store, session } = makeStore();
    session.data.set(VIEWS_KEY, JSON.stringify({ v: 42, views: [] }));
    await mount({ store });
    expect(status()).toContain("Éléments d’une vue enregistrée écartés");
    const menu = await openMenu("Vues");
    expect(menu.textContent).toContain("Aucune vue enregistrée.");
  });

  it("colonne disparue et filtre invalide : la vue reste utilisable, le nombre d'éléments écartés est annoncé", async () => {
    const { store, session } = makeStore();
    session.data.set(
      VIEWS_KEY,
      JSON.stringify({ v: 1, views: [{ id: "x", name: "Ancienne", layout: { disparue: { hidden: true }, city: { hidden: true } }, sort: [], filters: [{ columnId: "disparue", op: "eq", value: "a" }, { columnId: "limit", op: "gt", value: "abc" }, { columnId: "name", op: "contains", value: "ka" }] }], defaultId: "x" }),
    );
    await mount({ store });
    expect(status()).toContain("écartés parce qu’ils ne sont plus valides : 3.");
    expect(headers()).not.toContain("Ville");
    expect(rowCount()).toBe(2);
  });

  it("quota dépassé à l'enregistrement : annoncé, la vue reste utilisable pour la session de l'onglet", async () => {
    const { store } = makeStore();
    const full = { ...store, saveViews: () => Promise.resolve("quota" as const) };
    await mount({ store: full });
    await saveView("Pleine");
    expect(status()).toContain("Le stockage du navigateur est plein");
    const menu = await openMenu("Vues");
    expect(within(menu).getByRole("menuitem", { name: "Pleine" })).toBeDefined();
  });

  it("une lecture qui échoue (promesse rejetée) ouvre quand même la table", async () => {
    const { store } = makeStore();
    const broken = { ...store, loadLayout: () => Promise.reject(new Error("boom")), loadViews: () => Promise.reject(new Error("boom")) };
    await mount({ store: broken });
    expect(headers()).toHaveLength(6);
    expect(status()).toContain("indisponible");
  });
});

describe("7. isolation et déconnexion, de bout en bout", () => {
  it("deux utilisateurs et deux entreprises ne voient jamais les vues l'un de l'autre", async () => {
    const { store } = makeStore();
    const first = await mount({ store });
    await saveView("Vue de u1");
    first.unmount();
    document.body.replaceChildren();
    for (const scope of [{ ...ACME, utilisateur: "u2" }, { entreprise: "gamma", utilisateur: "u1" }]) {
      const other = await mount({ store, scope });
      const menu = await openMenu("Vues");
      expect(menu.textContent).toContain("Aucune vue enregistrée.");
      expect(menu.textContent).not.toContain("Vue de u1");
      other.unmount();
      document.body.replaceChildren();
    }
    await mount({ store });
    expect((await openMenu("Vues")).textContent).toContain("Vue de u1");
  });

  it("changer d'entreprise dans le composant ne laisse aucune vue de la précédente", async () => {
    const { store } = makeStore();
    const view = await mount({ store });
    await saveView("Secret acme");
    await view.update({ scope: { entreprise: "gamma", utilisateur: "u1" } });
    expect((await openMenu("Vues")).textContent).not.toContain("Secret acme");
  });

  it("politique de déconnexion : clear efface les vues nommées, la mise en page reste", async () => {
    const { store, session, local } = makeStore();
    const first = await mount({ store });
    await saveView("À effacer");
    const columns = await openMenu("Colonnes");
    await toggleItem(columns, "Ville");
    first.unmount();
    document.body.replaceChildren();
    await store.clear({ entreprise: "acme", utilisateur: "u1" });
    expect([...session.data.keys(), ...local.data.keys()].some((key) => key.includes(".views."))).toBe(false);
    await mount({ store });
    expect((await openMenu("Vues")).textContent).toContain("Aucune vue enregistrée.");
    expect(headers()).not.toContain("Ville");
  });
});
