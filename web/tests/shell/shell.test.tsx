// @vitest-environment jsdom
import { act, cleanup, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";

import { fr } from "@/i18n/locales/fr";
import { en } from "@/i18n/locales/en";

import "../dom-shims";
import { installMatchMedia } from "../dom-shims";
import { json, me, problem, renderApp } from "../auth/fake-api";

import { openMenu, profileButton } from "./helpers";
import { createServer, nav, NAVIGATION, TEST_SCREENS, testRoutes, VENTES, type Server } from "./world";

let server: Server;
const TITLE_SUFFIX = `Acme Logistique · ${fr.app.title}`;

beforeEach(() => {
  window.localStorage.clear();
  installMatchMedia(true);
  server = createServer();
});
afterEach(cleanup);

describe("navigation pilotée par le catalogue", () => {
  it("ne montre que Accueil tant qu'aucun écran de module n'existe, même si le serveur propose Ventes", async () => {
    renderApp(server.api, "/", "fr", testRoutes(TEST_SCREENS.slice(0, 1)));
    await screen.findByRole("heading", { level: 1, name: fr.shell.home.title });
    const sidebar = screen.getByRole("navigation", { name: fr.shell.nav.label });
    await waitFor(() => {
      expect(server.api.callsTo("GET", NAVIGATION)).toHaveLength(1);
    });
    expect(within(sidebar).getByRole("link", { name: fr.shell.nav.home })).toBeDefined();
    expect(within(sidebar).queryByText("Clients")).toBeNull();
    expect(within(sidebar).queryByText("Ventes")).toBeNull();
  });

  it("montre les entrées du serveur dont l'écran existe, pas les autres", async () => {
    renderApp(server.api, "/", "fr", testRoutes());
    const sidebar = await screen.findByRole("navigation", { name: fr.shell.nav.label });
    expect(await within(sidebar).findByRole("link", { name: "Clients" })).toBeDefined();
    expect(within(sidebar).getByText("Ventes")).toBeDefined();
    expect(within(sidebar).queryByRole("link", { name: "Devis" })).toBeNull();
  });

  it("un module sans aucun écran implémenté disparaît entièrement", async () => {
    server.api.on("GET", NAVIGATION, () =>
      json(nav("acme", [{ ...VENTES, items: [VENTES.items[1]] }])),
    );
    renderApp(server.api, "/", "fr", testRoutes());
    const sidebar = await screen.findByRole("navigation", { name: fr.shell.nav.label });
    await waitFor(() => {
      expect(server.api.callsTo("GET", NAVIGATION)).toHaveLength(1);
    });
    expect(within(sidebar).queryByText("Ventes")).toBeNull();
  });

  it("libellés du catalogue dans la langue de l'interface", async () => {
    renderApp(server.api, "/", "en", testRoutes());
    const sidebar = await screen.findByRole("navigation", { name: en.shell.nav.label });
    expect(await within(sidebar).findByRole("link", { name: "Customers" })).toBeDefined();
    expect(within(sidebar).getByText("Sales")).toBeDefined();
    fireEvent.click(screen.getByRole("button", { name: "Français" }));
    expect(await within(sidebar).findByRole("link", { name: "Clients" })).toBeDefined();
  });

  it("marque l'écran courant (aria-current) et change de page sans recharger", async () => {
    renderApp(server.api, "/", "fr", testRoutes());
    const link = await screen.findByRole("link", { name: "Clients" });
    expect(screen.getByRole("link", { name: fr.shell.nav.home }).getAttribute("aria-current")).toBe("page");
    fireEvent.click(link);
    expect(await screen.findByText("Écran clients")).toBeDefined();
    expect(screen.getByRole("link", { name: "Clients" }).getAttribute("aria-current")).toBe("page");
    expect(screen.getByRole("link", { name: fr.shell.nav.home }).getAttribute("aria-current")).toBeNull();
  });

  it("une panne de la navigation est annoncée, Accueil reste disponible, « Réessayer » relit", async () => {
    server.api.on("GET", NAVIGATION, problem(403, "company_suspended"));
    renderApp(server.api, "/", "fr", testRoutes());
    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText(fr.shell.nav.failed)).toBeDefined();
    expect(within(alert).getByText(fr.errors.codes.company_suspended)).toBeDefined();
    expect(screen.getByRole("link", { name: fr.shell.nav.home })).toBeDefined();
    server.api.on("GET", NAVIGATION, json(nav("acme", [VENTES])));
    fireEvent.click(within(alert).getByRole("button", { name: fr.shell.nav.retry }));
    expect(await screen.findByRole("link", { name: "Clients" })).toBeDefined();
    expect(screen.queryByText(fr.shell.nav.failed)).toBeNull();
  });

  it("indique le chargement de la navigation", async () => {
    server.api.on("GET", NAVIGATION, () => new Promise<Response>(() => undefined));
    renderApp(server.api, "/", "fr", testRoutes());
    expect(await screen.findByText(fr.shell.nav.loading)).toBeDefined();
  });
});

describe("titre de page et focus", () => {
  it("titre de l'onglet « Écran · Entreprise · Produit », sans voler le focus au premier affichage", async () => {
    renderApp(server.api, "/", "fr", testRoutes());
    const heading = await screen.findByRole("heading", { level: 1, name: fr.shell.home.title });
    expect(document.title).toBe(`${fr.shell.home.title} · ${TITLE_SUFFIX}`);
    expect(document.activeElement).not.toBe(heading);
  });

  it("à chaque changement d'écran : le titre suit et le focus va sur le <h1>", async () => {
    renderApp(server.api, "/", "fr", testRoutes());
    fireEvent.click(await screen.findByRole("link", { name: "Clients" }));
    const heading = await screen.findByRole("heading", { level: 1, name: fr.auth.company.title });
    await waitFor(() => {
      expect(document.activeElement).toBe(heading);
    });
    expect(document.title).toBe(`${fr.auth.company.title} · ${TITLE_SUFFIX}`);
  });

  it("le titre suit la langue", async () => {
    renderApp(server.api, "/", "fr", testRoutes());
    await screen.findByRole("heading", { level: 1, name: fr.shell.home.title });
    fireEvent.click(screen.getByRole("button", { name: "English" }));
    await screen.findByRole("heading", { level: 1, name: en.shell.home.title });
    expect(document.title).toBe(`${en.shell.home.title} · Acme Logistique · ${en.app.title}`);
  });

  it("le lien d'évitement donne le focus au contenu, sans changer l'adresse", async () => {
    const services = renderApp(server.api, "/", "fr", testRoutes());
    await screen.findByRole("heading", { level: 1 });
    fireEvent.click(screen.getByRole("link", { name: fr.shell.skip }));
    expect(document.activeElement?.tagName).toBe("MAIN");
    expect(services.router.state.location.hash).toBe("");
  });

  it("un écran qui plante n'emporte pas la coquille", async () => {
    renderApp(server.api, "/panne", "fr", testRoutes());
    expect(await screen.findByText(fr.shell.content.failed)).toBeDefined();
    expect(screen.getByRole("navigation", { name: fr.shell.nav.label })).toBeDefined();
    expect(profileButton()).toBeDefined();
  });
});

describe("profil", () => {
  it("rôle TRADUIT, jamais le code brut", async () => {
    renderApp(server.api, "/", "fr", testRoutes());
    const menu = await openMenu(await waitForProfile());
    expect(within(menu).getByText("Rôle : Lecteur")).toBeDefined();
    expect(document.body.textContent).not.toContain("lecteur");
  });

  it("rôle traduit en anglais", async () => {
    renderApp(server.api, "/", "en", testRoutes());
    const menu = await openMenu(await waitForProfile(/^Profile: /));
    expect(within(menu).getByText("Role: Viewer")).toBeDefined();
  });

  it("rôle inconnu : repli lisible, jamais le code", async () => {
    server.current = me({ role: "responsable_stock" });
    renderApp(server.api, "/", "fr", testRoutes());
    const menu = await openMenu(await waitForProfile());
    expect(within(menu).getByText("Rôle : Responsable stock")).toBeDefined();
    expect(document.body.textContent).not.toContain("responsable_stock");
  });

  it("sans rôle : aucune ligne de rôle", async () => {
    server.current = me({ role: null });
    renderApp(server.api, "/", "fr", testRoutes());
    const menu = await openMenu(await waitForProfile());
    expect(within(menu).queryByText(/^Rôle/)).toBeNull();
  });

  it("initiales du nom ; icône neutre s'il n'y a aucune lettre", async () => {
    renderApp(server.api, "/", "fr", testRoutes());
    expect((await waitForProfile()).textContent).toBe("AA");
    cleanup();
    server.current = me({ utilisateur: { id: "u9", email: "x@y.test", nom: "123 !!" } });
    renderApp(server.api, "/", "fr", testRoutes());
    expect((await waitForProfile()).textContent).toBe("");
  });

  it("nom, courriel et déconnexion dans le menu", async () => {
    renderApp(server.api, "/", "fr", testRoutes());
    const menu = await openMenu(await waitForProfile());
    expect(within(menu).getByText("Administrateur Acme")).toBeDefined();
    expect(within(menu).getByText("admin@dev.vorpal.test")).toBeDefined();
    expect(within(menu).getByRole("menuitem", { name: fr.shell.profile.signOut })).toBeDefined();
  });
});

describe("connexion", () => {
  it("« En ligne » puis « Connexion perdue » sur panne réseau, puis retour", async () => {
    renderApp(server.api, "/", "fr", testRoutes());
    const pill = await screen.findByText(fr.shell.connection.online);
    expect(pill.closest("[role=status]")).not.toBeNull();
    await act(async () => {
      window.dispatchEvent(new Event("offline"));
      await Promise.resolve();
    });
    expect(await screen.findByText(fr.shell.connection.offline)).toBeDefined();
    await act(async () => {
      window.dispatchEvent(new Event("online"));
      await Promise.resolve();
    });
    expect(await screen.findByText(fr.shell.connection.online)).toBeDefined();
  });

  it("reprend l'état hors ligne de navigator dès son montage", async () => {
    const descriptor = Object.getOwnPropertyDescriptor(window.navigator, "onLine");
    Object.defineProperty(window.navigator, "onLine", { configurable: true, value: false });
    try {
      renderApp(server.api, "/", "fr", testRoutes());
      expect(await screen.findByText(fr.shell.connection.offline)).toBeDefined();
    } finally {
      if (descriptor) {
        Object.defineProperty(window.navigator, "onLine", descriptor);
      } else {
        Object.defineProperty(window.navigator, "onLine", { configurable: true, value: true });
      }
    }
  });

  it("une réponse du serveur, même en erreur, vaut « joignable »", async () => {
    server.api.on("GET", NAVIGATION, problem(409, "version_conflict"));
    const services = renderApp(server.api, "/", "fr", testRoutes());
    await screen.findByRole("alert");
    expect(services.api.connection.get()).toBe(true);
  });

  it("une panne réseau d'une requête passe la pastille en « Connexion perdue »", async () => {
    server.api.on("GET", NAVIGATION, () => {
      throw new TypeError("fetch failed");
    });
    renderApp(server.api, "/", "fr", testRoutes());
    expect(await screen.findByText(fr.shell.connection.offline)).toBeDefined();
    // Le serveur revient : la relance automatique de la requête réussit, la pastille repasse « En ligne ».
    server.api.on("GET", NAVIGATION, json(nav("acme", [VENTES])));
    expect(await screen.findByText(fr.shell.connection.online, {}, { timeout: 4000 })).toBeDefined();
  }, 8000);
});

async function waitForProfile(name: RegExp = /^Profil : /): Promise<HTMLElement> {
  return screen.findByRole("button", { name });
}

