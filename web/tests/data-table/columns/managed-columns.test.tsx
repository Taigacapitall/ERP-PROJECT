// @vitest-environment jsdom
import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { QueryChange } from "@/components/data-table/grid/types";

import { focusCell, useGridEnvironment } from "../grid/harness";
import { ACME, grid, headers, makeStore, mount, openMenu, rowCount, settle, status, toggleItem } from "../managed-harness";
import { must } from "../must";

useGridEnvironment();

const shown = headers;
const layoutKeys = (area: { readonly data: Map<string, string> }) => [...area.data.keys()].filter((key) => key.includes(".layout."));

describe("2. menu « Colonnes » : masquer, afficher, figer", () => {
  it("chaque colonne a une case avec son libellé ; masquer retire la colonne de la grille et l'annonce", async () => {
    await mount();
    const menu = await openMenu("Colonnes");
    expect(within(menu).getAllByRole("menuitemcheckbox", { name: "Ville" })).toHaveLength(2);
    await toggleItem(menu, "Ville");
    expect(shown()).toEqual(["Code", "Nom", "Statut", "Plafond", "Depuis"]);
    expect(grid().getAttribute("aria-colcount")).toBe("5");
    expect(status()).toContain("Colonne masquée : Ville.");
    await toggleItem(menu, "Ville");
    expect(shown()).toContain("Ville");
    expect(status()).toContain("Colonne affichée : Ville.");
  });

  it("une colonne non masquable a sa case grisée", async () => {
    await mount();
    const menu = await openMenu("Colonnes");
    const code = must(within(menu).getAllByRole("menuitemcheckbox", { name: "Code" })[0]);
    expect(code.getAttribute("aria-disabled")).toBe("true");
    fireEvent.click(code);
    await settle();
    expect(shown()).toContain("Code");
  });

  it("il reste toujours une colonne visible : la dernière case est grisée et le texte l'explique", async () => {
    await mount({ columns: [{ id: "a", header: "A", type: "text", accessor: () => "x" }, { id: "b", header: "B", type: "text", accessor: () => "y" }] });
    const menu = await openMenu("Colonnes");
    await toggleItem(menu, "A");
    expect(shown()).toEqual(["B"]);
    expect(within(menu).getAllByRole("menuitemcheckbox", { name: "B" })[0]?.getAttribute("aria-disabled")).toBe("true");
    expect(menu.textContent).toContain("Au moins une colonne doit rester affichée.");
  });

  it("fige jusqu'à trois colonnes : les figées passent devant, la quatrième est refusée avec une explication", async () => {
    await mount();
    const menu = await openMenu("Colonnes");
    await toggleItem(menu, "Plafond", 1);
    await toggleItem(menu, "Statut", 1);
    await toggleItem(menu, "Ville", 1);
    // Les figées gardent l'ordre de déclaration entre elles, puis viennent les autres.
    expect(shown()).toEqual(["Ville", "Statut", "Plafond", "Code", "Nom", "Depuis"]);
    expect(status()).toContain("Colonne figée : Ville.");
    expect(within(menu).getAllByRole("menuitemcheckbox", { name: "Nom" })[1]?.getAttribute("aria-disabled")).toBe("true");
    expect(menu.textContent).toContain("3 colonnes figées au plus.");
    await toggleItem(menu, "Statut", 1);
    expect(shown()).toEqual(["Ville", "Plafond", "Code", "Nom", "Statut", "Depuis"]);
    expect(status()).toContain("Colonne libérée : Statut.");
  });

  it("le focus revient au bouton « Colonnes » à la fermeture du menu", async () => {
    await mount();
    const trigger = screen.getByRole("button", { name: "Colonnes" });
    await openMenu("Colonnes");
    fireEvent.keyDown(screen.getByRole("menu"), { key: "Escape" });
    await waitFor(() => {
      expect(document.activeElement).toBe(trigger);
    });
  });

  it("masquer la colonne de la cellule active : la cellule active passe à la colonne voisine", async () => {
    await mount();
    focusCell(grid(), 1, 2); // « Ville »
    const menu = await openMenu("Colonnes");
    await toggleItem(menu, "Ville");
    fireEvent.keyDown(menu, { key: "Escape" });
    await settle();
    expect(grid().querySelector('[tabindex="0"]')?.getAttribute("data-cell")).toBe("1:2");
    expect(grid().querySelector('[tabindex="0"]')?.textContent).toBe("Actif");
  });

  it("anglais : libellés du menu et annonces traduits", async () => {
    await mount({}, "en");
    const menu = await openMenu("Columns");
    await toggleItem(menu, "Ville");
    expect(menu.textContent).toContain("Freeze on the left");
    expect(status()).toContain("Column hidden: Ville.");
  });
});

describe("4. filtres cachés : signalés, toujours appliqués", () => {
  const filtered = { defaultFilters: [{ columnId: "city", op: "eq", value: "Kolwezi" }] } as const;

  it("l'indicateur compte tous les filtres et dit combien portent sur une colonne masquée", async () => {
    await mount(filtered);
    expect(screen.getByText("Filtres actifs (1)")).toBeDefined();
    expect(screen.queryByText(/sur une colonne masquée/)).toBeNull();
    const menu = await openMenu("Colonnes");
    await toggleItem(menu, "Ville");
    expect(screen.getByText("Filtres actifs (1)")).toBeDefined();
    expect(screen.getByText("dont 1 sur une colonne masquée")).toBeDefined();
    expect(status()).toContain("Colonne masquée : Ville. Un filtre ou un tri reste actif sur cette colonne.");
  });

  it("le filtre reste appliqué (une seule ligne) et sa pastille reste effaçable", async () => {
    await mount(filtered);
    const menu = await openMenu("Colonnes");
    await toggleItem(menu, "Ville");
    expect(rowCount()).toBe(2);
    fireEvent.click(screen.getByRole("button", { name: /Effacer le filtre : Ville/, hidden: true }));
    await settle();
    expect(rowCount()).toBe(6);
  });

  it("un tri sur une colonne masquée est signalé par son nom", async () => {
    await mount({ defaultSort: [{ columnId: "city", direction: "asc" }] });
    expect(screen.queryByText(/Tri sur une colonne masquée/)).toBeNull();
    const menu = await openMenu("Colonnes");
    await toggleItem(menu, "Ville");
    expect(screen.getByText("Tri sur une colonne masquée : Ville")).toBeDefined();
  });

  it("mode serveur : la requête émise est inchangée par le masquage (aucun nouvel appel)", async () => {
    const onQueryChange = vi.fn<(change: QueryChange) => void>();
    const serverFields = [{ name: "city", kind: "string", ops: ["eq"], sortable: true }] as const;
    await mount({ mode: "server", serverFields, onQueryChange, ...filtered });
    expect(onQueryChange).toHaveBeenCalledTimes(1);
    const first = must(onQueryChange.mock.calls[0])[0];
    expect(first.params).toEqual([["filter[city]", "Kolwezi"]]);
    const menu = await openMenu("Colonnes");
    await toggleItem(menu, "Ville");
    await toggleItem(menu, "Nom");
    await toggleItem(menu, "Ville");
    expect(onQueryChange).toHaveBeenCalledTimes(1);
  });
});

describe("mise en page mémorisée automatiquement", () => {
  it("revient à la réouverture, pour le même utilisateur seulement", async () => {
    const { store, local } = makeStore();
    const first = await mount({ store });
    const menu = await openMenu("Colonnes");
    await toggleItem(menu, "Ville");
    await toggleItem(menu, "Plafond", 1);
    expect(layoutKeys(local)).toHaveLength(1);
    first.unmount();
    await mount({ store });
    expect(headers()).toEqual(["Plafond", "Code", "Nom", "Statut", "Depuis"]);
    // Un autre utilisateur du même navigateur retrouve la mise en page d'origine.
    document.body.replaceChildren();
    await mount({ store, scope: { ...ACME, utilisateur: "u2" } });
    expect(headers()).toHaveLength(6);
  });

  it("changer d'entreprise dans le même composant remet tout à zéro : aucune fuite d'état", async () => {
    const { store } = makeStore();
    const view = await mount({ store });
    const menu = await openMenu("Colonnes");
    await toggleItem(menu, "Ville");
    fireEvent.keyDown(menu, { key: "Escape" });
    await settle();
    expect(headers()).toHaveLength(5);
    await view.update({ scope: { entreprise: "gamma", utilisateur: "u1" } });
    expect(headers()).toHaveLength(6);
    await view.update({ scope: ACME });
    expect(headers()).toHaveLength(5);
  });

  it("stockage indisponible : la table fonctionne, l'état dégradé est annoncé", async () => {
    const { createLocalViewStore } = await import("@/components/data-table/views/local-store");
    await mount({ store: createLocalViewStore({ persistent: () => null, session: () => null }) });
    expect(status()).toContain("Le stockage du navigateur est indisponible");
    const menu = await openMenu("Colonnes");
    await toggleItem(menu, "Ville");
    expect(headers()).toHaveLength(5);
  });

  it("sans session (scope nul) : rien n'est mémorisé et il n'y a pas de menu des vues", async () => {
    const { store, local, session } = makeStore();
    await mount({ store, scope: null });
    const menu = await openMenu("Colonnes");
    await toggleItem(menu, "Ville");
    expect(local.data.size + session.data.size).toBe(0);
    expect(screen.queryByRole("button", { name: "Vues" })).toBeNull();
  });
});
