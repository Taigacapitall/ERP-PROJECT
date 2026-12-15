// @vitest-environment jsdom
// Écran étroit : la barre latérale devient un tiroir (une seule navigation dans la page à la fois).
import { act, cleanup, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";

import { fr } from "@/i18n/locales/fr";

import "../dom-shims";
import { installMatchMedia } from "../dom-shims";
import { renderApp } from "../auth/fake-api";

import { createServer, testRoutes, type Server } from "./world";

let server: Server;
let media: ReturnType<typeof installMatchMedia>;

beforeEach(() => {
  window.localStorage.clear();
  media = installMatchMedia(false);
  server = createServer();
});
afterEach(cleanup);

const openButton = () => screen.findByRole("button", { name: fr.shell.nav.open });

describe("tiroir", () => {
  it("écran étroit : pas de barre latérale fixe, un bouton de menu ; une seule navigation à la fois", async () => {
    renderApp(server.api, "/", "fr", testRoutes());
    await openButton();
    expect(screen.queryByRole("navigation")).toBeNull();
    fireEvent.click(await openButton());
    const dialog = await screen.findByRole("dialog", { name: fr.shell.nav.label });
    expect(screen.getAllByRole("navigation")).toHaveLength(1);
    expect(await within(dialog).findByRole("link", { name: "Clients" })).toBeDefined();
    expect(within(dialog).getByRole("link", { name: fr.shell.nav.home })).toBeDefined();
  });

  it("Échap ferme le tiroir et rend le focus au bouton du menu", async () => {
    renderApp(server.api, "/", "fr", testRoutes());
    const trigger = await openButton();
    fireEvent.click(trigger);
    const dialog = await screen.findByRole("dialog");
    fireEvent.keyDown(dialog, { key: "Escape" });
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).toBeNull();
    });
    await waitFor(() => {
      expect(document.activeElement).toBe(trigger);
    });
  });

  it("choisir un écran ferme le tiroir et met le focus sur le titre de la page", async () => {
    renderApp(server.api, "/", "fr", testRoutes());
    fireEvent.click(await openButton());
    const dialog = await screen.findByRole("dialog");
    fireEvent.click(await within(dialog).findByRole("link", { name: "Clients" }));
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).toBeNull();
    });
    const heading = await screen.findByRole("heading", { level: 1, name: fr.auth.company.title });
    await waitFor(() => {
      expect(document.activeElement).toBe(heading);
    });
  });

  it("le bouton « Fermer » ferme le tiroir", async () => {
    renderApp(server.api, "/", "fr", testRoutes());
    fireEvent.click(await openButton());
    fireEvent.click(await screen.findByRole("button", { name: fr.shell.nav.close }));
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).toBeNull();
    });
  });

  it("passer en écran large referme le tiroir et montre la barre latérale ; le retour étroit ne le rouvre pas", async () => {
    renderApp(server.api, "/", "fr", testRoutes());
    fireEvent.click(await openButton());
    await screen.findByRole("dialog");
    act(() => {
      media.setWide(true);
    });
    expect(await screen.findByRole("navigation", { name: fr.shell.nav.label })).toBeDefined();
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.queryByRole("button", { name: fr.shell.nav.open })).toBeNull();
    act(() => {
      media.setWide(false);
    });
    await openButton();
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("le sélecteur d'entreprise et le profil restent accessibles en écran étroit", async () => {
    renderApp(server.api, "/", "fr", testRoutes());
    expect(await screen.findByRole("button", { name: "Entreprise : Acme Logistique" })).toBeDefined();
    expect(screen.getByRole("button", { name: /^Profil : / })).toBeDefined();
    expect(screen.getByText(fr.shell.connection.online)).toBeDefined();
  });
});
