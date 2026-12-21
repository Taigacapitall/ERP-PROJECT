// @vitest-environment jsdom
import { act, fireEvent, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { MAX_RESIZE_WIDTH, MIN_RESIZE_WIDTH, RESIZE_STEP } from "@/components/data-table/columns/state";

import { focusCell, press, useGridEnvironment } from "./../grid/harness";
import { grid, headers, makeStore, mount, openMenu, settle, status, toggleItem } from "../managed-harness";
import { must } from "../must";

useGridEnvironment();

const header = (name: string) => within(grid()).getByRole("columnheader", { name: new RegExp(`^${name}`), hidden: true });
const handle = (id: string) => must(grid().querySelector<HTMLElement>(`[data-resize-handle="${id}"]`));
const widthOf = (name: string) => must(header(name).parentElement).style.getPropertyValue("grid-template-columns");
const stored = (area: { readonly data: Map<string, string> }) => [...area.data.entries()].find(([key]) => key.includes(".layout."))?.[1] ?? null;

describe("3. redimensionnement à la souris", () => {
  it("chaque en-tête a une poignée ; elle ne déclenche pas le tri", async () => {
    await mount();
    expect(grid().querySelectorAll("[data-resize-handle]")).toHaveLength(6);
    fireEvent.click(handle("name"));
    expect(header("Nom").getAttribute("aria-sort")).toBe("none");
  });

  it("glisser change la largeur, bornée, et mémorise à la fin seulement", async () => {
    const { store, local } = makeStore();
    await mount({ store });
    const target = handle("name");
    fireEvent.pointerDown(target, { clientX: 300, pointerId: 1, button: 0, pointerType: "mouse" });
    fireEvent.pointerMove(document, { clientX: 380, pointerId: 1 });
    // Largeur de départ : 128 (jsdom ne mesure pas) + 80.
    expect(widthOf("Nom")).toContain("208px");
    expect(stored(local)).toBeNull();
    fireEvent.pointerUp(document, { clientX: 380, pointerId: 1 });
    await settle();
    expect(JSON.parse(must(stored(local)))).toEqual({ v: 1, columns: { name: { width: 208 } } });
    expect(status()).toContain("Largeur de Nom : 208 pixels.");
  });

  it("respecte les bornes de 60 et 600 px", async () => {
    await mount();
    const target = handle("name");
    fireEvent.pointerDown(target, { clientX: 500, pointerId: 1, button: 0, pointerType: "mouse" });
    fireEvent.pointerMove(document, { clientX: -2000, pointerId: 1 });
    fireEvent.pointerUp(document, { clientX: -2000, pointerId: 1 });
    expect(widthOf("Nom")).toContain(`${String(MIN_RESIZE_WIDTH)}px`);
    fireEvent.pointerDown(target, { clientX: 0, pointerId: 2, button: 0, pointerType: "mouse" });
    fireEvent.pointerMove(document, { clientX: 5000, pointerId: 2 });
    fireEvent.pointerUp(document, { clientX: 5000, pointerId: 2 });
    expect(widthOf("Nom")).toContain(`${String(MAX_RESIZE_WIDTH)}px`);
  });

  it("un bouton autre que le principal n'enclenche rien ; les écouteurs sont retirés à la fin", async () => {
    await mount();
    fireEvent.pointerDown(handle("name"), { clientX: 10, pointerId: 1, button: 2, pointerType: "mouse" });
    fireEvent.pointerMove(document, { clientX: 400, pointerId: 1 });
    expect(widthOf("Nom")).not.toContain("px 400");
    fireEvent.pointerDown(handle("name"), { clientX: 10, pointerId: 1, button: 0, pointerType: "mouse" });
    fireEvent.pointerUp(document, { clientX: 10, pointerId: 1 });
    const before = widthOf("Nom");
    fireEvent.pointerMove(document, { clientX: 900, pointerId: 1 });
    expect(widthOf("Nom")).toBe(before);
  });

  it("le double clic sur la poignée rétablit la largeur déclarée et l'annonce", async () => {
    await mount();
    fireEvent.pointerDown(handle("name"), { clientX: 0, pointerId: 1, button: 0, pointerType: "mouse" });
    fireEvent.pointerMove(document, { clientX: 100, pointerId: 1 });
    fireEvent.pointerUp(document, { clientX: 100, pointerId: 1 });
    expect(widthOf("Nom")).toContain("228px");
    fireEvent.doubleClick(handle("name"));
    expect(widthOf("Nom")).not.toContain("228px");
    expect(status()).toContain("Largeur de Nom rétablie.");
  });

  it("démonter pendant un glissement ne laisse aucun écouteur actif", async () => {
    const { unmount } = await mount();
    fireEvent.pointerDown(handle("name"), { clientX: 0, pointerId: 1, button: 0, pointerType: "mouse" });
    unmount();
    expect(() => {
      fireEvent.pointerMove(document, { clientX: 50, pointerId: 1 });
      fireEvent.pointerUp(document, { clientX: 50, pointerId: 1 });
    }).not.toThrow();
  });
});

describe("3. redimensionnement au clavier", () => {
  it("Ctrl + Maj + flèche droite ou gauche, sur un en-tête, change la largeur d'un pas et l'annonce", async () => {
    const { store, local } = makeStore();
    await mount({ store });
    focusCell(grid(), -1, 1);
    press("ArrowRight", { ctrlKey: true, shiftKey: true });
    expect(widthOf("Nom")).toContain(`${String(128 + RESIZE_STEP)}px`);
    expect(status()).toContain(`Largeur de Nom : ${String(128 + RESIZE_STEP)} pixels.`);
    press("ArrowLeft", { ctrlKey: true, shiftKey: true });
    press("ArrowLeft", { ctrlKey: true, shiftKey: true });
    expect(widthOf("Nom")).toContain(`${String(128 - RESIZE_STEP)}px`);
    await settle();
    expect(JSON.parse(must(stored(local)))).toEqual({ v: 1, columns: { name: { width: 128 - RESIZE_STEP } } });
  });

  it("repart de la largeur déclarée quand elle existe, et s'arrête aux bornes", async () => {
    await mount();
    focusCell(grid(), -1, 0); // « Code » : 110 px déclarés
    press("ArrowRight", { ctrlKey: true, shiftKey: true });
    expect(widthOf("Code")).toContain(`${String(110 + RESIZE_STEP)}px`);
    for (let n = 0; n < 60; n += 1) press("ArrowLeft", { ctrlKey: true, shiftKey: true });
    expect(widthOf("Code")).toContain(`${String(MIN_RESIZE_WIDTH)}px`);
    for (let n = 0; n < 60; n += 1) press("ArrowRight", { ctrlKey: true, shiftKey: true });
    expect(widthOf("Code")).toContain(`${String(MAX_RESIZE_WIDTH)}px`);
  });

  it("ne fait rien sur une cellule de données (Maj + flèches y étendent la plage)", async () => {
    await mount();
    const before = widthOf("Nom");
    focusCell(grid(), 0, 1);
    press("ArrowRight", { ctrlKey: true, shiftKey: true });
    expect(widthOf("Nom")).toBe(before);
  });

  it("le raccourci est documenté dans l'aide « ? »", async () => {
    await mount();
    focusCell(grid(), -1, 1);
    press("?");
    const dialog = await screen.findByRole("dialog");
    expect(dialog.textContent).toContain("Ctrl + Maj + ←, →");
    expect(dialog.textContent).toContain("Élargir ou rétrécir la colonne");
  });
});

describe("3. mise en page rétablie", () => {
  it("« Rétablir la mise en page » efface largeurs, masquages et figements", async () => {
    await mount();
    focusCell(grid(), -1, 1);
    press("ArrowRight", { ctrlKey: true, shiftKey: true });
    const menu = await openMenu("Colonnes");
    await toggleItem(menu, "Ville");
    fireEvent.click(within(menu).getByRole("menuitem", { name: "Rétablir la mise en page" }));
    await settle();
    expect(headers()).toContain("Ville");
    expect(widthOf("Nom")).not.toContain(`${String(128 + RESIZE_STEP)}px`);
    await act(async () => {
      await Promise.resolve();
    });
    expect(status()).toContain("Mise en page rétablie.");
  });
});
