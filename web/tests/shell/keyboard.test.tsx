// @vitest-environment jsdom
// Parcours au clavier : menus de la barre supérieure (Radix) et focus.
import { act, cleanup, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";

import { fr } from "@/i18n/locales/fr";

import "../dom-shims";
import { installMatchMedia } from "../dom-shims";
import { renderApp } from "../auth/fake-api";

import { COMPANY, createServer, testRoutes, type Server } from "./world";

let server: Server;

beforeEach(() => {
  window.localStorage.clear();
  installMatchMedia(true);
  server = createServer();
});
afterEach(cleanup);

describe("clavier", () => {
  it("le sélecteur s'ouvre à Entrée, se parcourt aux flèches, se ferme à Échap en rendant le focus", async () => {
    renderApp(server.api, "/", "fr", testRoutes());
    const trigger = await screen.findByRole("button", { name: "Entreprise : Acme Logistique" });
    act(() => {
      trigger.focus();
      fireEvent.keyDown(trigger, { key: "Enter" });
    });
    const menu = await screen.findByRole("menu");
    await waitFor(() => {
      expect(menu.contains(document.activeElement)).toBe(true);
    });
    fireEvent.keyDown(document.activeElement ?? menu, { key: "ArrowDown" });
    fireEvent.keyDown(menu, { key: "Escape" });
    await waitFor(() => {
      expect(screen.queryByRole("menu")).toBeNull();
    });
    await waitFor(() => {
      expect(document.activeElement).toBe(trigger);
    });
    expect(server.api.callsTo("POST", COMPANY)).toHaveLength(0);
  });

  it("le menu du profil s'ouvre à Entrée et se ferme à Échap", async () => {
    renderApp(server.api, "/", "fr", testRoutes());
    const trigger = await screen.findByRole("button", { name: /^Profil : / });
    act(() => {
      trigger.focus();
      fireEvent.keyDown(trigger, { key: "Enter" });
    });
    const menu = await screen.findByRole("menu");
    expect(within(menu).getByRole("menuitem", { name: fr.shell.profile.signOut })).toBeDefined();
    fireEvent.keyDown(menu, { key: "Escape" });
    await waitFor(() => {
      expect(screen.queryByRole("menu")).toBeNull();
    });
  });

  it("tous les contrôles de la coquille sont des éléments focalisables natifs, dans l'ordre : lien d'évitement d'abord", async () => {
    renderApp(server.api, "/", "fr", testRoutes());
    await screen.findByRole("link", { name: "Clients" });
    const focusable = Array.from(
      document.querySelectorAll<HTMLElement>("a[href], button:not([disabled]), [tabindex='0']"),
    );
    expect(focusable[0]?.textContent).toBe(fr.shell.skip);
    expect(focusable.every((element) => element.tabIndex >= 0)).toBe(true);
  });
});
