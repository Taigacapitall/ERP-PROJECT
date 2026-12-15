// @vitest-environment jsdom
// Changement d'entreprise sans fuite d'état, réponses tardives, deux onglets.
import { act, cleanup, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { fr } from "@/i18n/locales/fr";
import type { SessionState } from "@/features/auth/session/state";

import "../dom-shims";
import { installMatchMedia } from "../dom-shims";
import { COMPANIES, json, me, problem, renderApp } from "../auth/fake-api";

import { companyButton, openMenu, profileButton } from "./helpers";
import {
  ACME_ADMIN,
  BETA_ADMIN,
  COMPANY,
  createServer,
  LOGOUT,
  ME,
  nav,
  NAVIGATION,
  testRoutes,
  VENTES,
  type Server,
} from "./world";

let server: Server;

beforeEach(() => {
  window.localStorage.clear();
  installMatchMedia(true);
  server = createServer();
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

async function switchTo(name: RegExp) {
  const menu = await openMenu(await screen.findByRole("button", { name: /^Entreprise : / }));
  fireEvent.click(within(menu).getByRole("menuitemradio", { name }));
}

function sessionOf(services: ReturnType<typeof renderApp>): SessionState | undefined {
  return services.queryClient.getQueryData<SessionState>(["session"]);
}

function keys(services: ReturnType<typeof renderApp>): string[] {
  return services.queryClient
    .getQueryCache()
    .getAll()
    .map((query) => JSON.stringify(query.queryKey))
    .sort();
}

describe("sélecteur d'entreprise", () => {
  it("une seule entreprise : simple libellé, rien à choisir", async () => {
    server.current = me({ entreprise: COMPANIES.ACME, entreprises: [COMPANIES.ACME] });
    renderApp(server.api, "/", "fr", testRoutes());
    expect(await screen.findByRole("group", { name: "Entreprise : Acme Logistique" })).toBeDefined();
    expect(screen.queryByRole("button", { name: /^Entreprise : / })).toBeNull();
  });

  it("propose les entreprises, marque la courante, désactive celles qui ne sont pas actives", async () => {
    server.current = me({
      entreprise: COMPANIES.ACME,
      entreprises: [COMPANIES.ACME, COMPANIES.BETA, { id: "c3", slug: "gamma", nom: "Gamma", statut: "suspendue" }],
    });
    renderApp(server.api, "/", "fr", testRoutes());
    const menu = await openMenu(await screen.findByRole("button", { name: "Entreprise : Acme Logistique" }));
    const acme = within(menu).getByRole("menuitemradio", { name: /Acme Logistique/ });
    expect(acme.getAttribute("aria-checked")).toBe("true");
    const gamma = within(menu).getByRole("menuitemradio", { name: /Gamma/ });
    expect(gamma.getAttribute("aria-disabled")).toBe("true");
    expect(within(gamma).getByText(fr.auth.company.status.suspendue)).toBeDefined();
    fireEvent.click(gamma);
    expect(server.api.callsTo("POST", COMPANY)).toHaveLength(0);
  });

  it("choisir l'entreprise courante ne fait rien", async () => {
    renderApp(server.api, "/", "fr", testRoutes());
    const menu = await openMenu(await screen.findByRole("button", { name: /^Entreprise : / }));
    fireEvent.click(within(menu).getByRole("menuitemradio", { name: /Acme Logistique/ }));
    expect(server.api.callsTo("POST", COMPANY)).toHaveLength(0);
  });
});

describe("changement d'entreprise", () => {
  it("aucun état de l'entreprise précédente ne survit : contenu remonté, cache vidé, focus sur le titre", async () => {
    const services = renderApp(server.api, "/", "fr", testRoutes());
    const counter = await screen.findByRole("button", { name: "compteur 0" });
    fireEvent.click(counter);
    fireEvent.click(screen.getByRole("button", { name: "compteur 1" }));
    expect(await screen.findByRole("link", { name: "Clients" })).toBeDefined();
    expect(keys(services)).toContain(JSON.stringify(["navigation", "acme"]));

    await switchTo(/Beta Services/);

    expect(await screen.findByRole("button", { name: "Entreprise : Beta Services" })).toBeDefined();
    expect(screen.getByRole("button", { name: "compteur 0" })).toBeDefined(); // état local perdu : contenu remonté
    await waitFor(() => {
      expect(screen.queryByRole("link", { name: "Clients" })).toBeNull(); // Beta n'a pas Ventes
    });
    expect(keys(services)).toEqual([JSON.stringify(["navigation", "beta"]), JSON.stringify(["session"])]);
    expect(document.title).toContain("Beta Services");
    await waitFor(() => {
      expect(document.activeElement).toBe(screen.getByRole("heading", { level: 1 }));
    });
    expect(server.api.callsTo("POST", COMPANY)[0]?.body).toEqual({ entreprise: "beta" });
    expect(server.api.callsTo("POST", COMPANY)[0]?.headers.get("X-CSRF-Token")).toBe("jeton-csrf-1");
    expect(services.api.csrf.get()).toBe("jeton-2");
    const menu = await openMenu(profileButton());
    expect(within(menu).getByText("Rôle : Administrateur")).toBeDefined(); // le rôle suit l'entreprise
  });

  it("retourne à l'accueil après le changement", async () => {
    const services = renderApp(server.api, "/ventes/clients", "fr", testRoutes());
    await screen.findByText("Écran clients");
    await switchTo(/Beta Services/);
    await waitFor(() => {
      expect(services.router.state.location.pathname).toBe("/");
    });
  });

  it("une réponse TARDIVE de l'entreprise précédente n'atteint ni l'écran ni le cache", async () => {
    let release: (response: Response) => void = () => undefined;
    server.api.on("GET", NAVIGATION, () => new Promise<Response>((resolve) => {
      release = resolve;
    }));
    const services = renderApp(server.api, "/", "fr", testRoutes());
    await waitFor(() => {
      expect(server.api.callsTo("GET", NAVIGATION)).toHaveLength(1);
    });
    const stale = release;
    server.api.on("GET", NAVIGATION, () => json(nav(server.current.entreprise?.slug ?? "", [])));

    await switchTo(/Beta Services/);
    await screen.findByRole("button", { name: "Entreprise : Beta Services" });

    stale(json(nav("acme", [VENTES]))); // arrive après le changement
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 30));
    });
    expect(screen.queryByRole("link", { name: "Clients" })).toBeNull();
    expect(keys(services)).not.toContain(JSON.stringify(["navigation", "acme"]));
  });

  it("une requête de l'ancienne entreprise qui reçoit 401 après la rotation ne déconnecte pas", async () => {
    let release: (response: Response) => void = () => undefined;
    server.api.on("GET", NAVIGATION, () => {
      return new Promise<Response>((resolve) => {
        release = resolve;
      });
    });
    const services = renderApp(server.api, "/", "fr", testRoutes());
    await waitFor(() => {
      expect(server.api.callsTo("GET", NAVIGATION)).toHaveLength(1);
    });
    const stale = release;
    server.api.on("GET", NAVIGATION, () => json(nav("beta", [])));

    await switchTo(/Beta Services/);
    await screen.findByRole("button", { name: "Entreprise : Beta Services" });

    stale(problem(401, "session_expired")); // l'ancienne session a été révoquée par la rotation
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 30));
    });
    expect(sessionOf(services)?.status).toBe("authenticated");
    expect(screen.queryByText(fr.auth.notice.expired)).toBeNull();
    expect(services.api.csrf.get()).toBe("jeton-2");
  });

  it("une requête HORS cache en vol (appel direct) est coupée aussi : son 401 tardif ne déconnecte pas", async () => {
    let release: (response: Response) => void = () => undefined;
    server.api.on("GET", "/api/v1/company", () => new Promise<Response>((resolve) => {
      release = resolve;
    }));
    const services = renderApp(server.api, "/", "fr", testRoutes());
    await screen.findByRole("link", { name: "Clients" });
    const direct = services.api.http.GET("/api/v1/company").catch((error: unknown) => error);
    await waitFor(() => {
      expect(server.api.callsTo("GET", "/api/v1/company")).toHaveLength(1);
    });
    await switchTo(/Beta Services/);
    await screen.findByRole("button", { name: "Entreprise : Beta Services" });
    release(problem(401, "session_expired"));
    const outcome = await direct;
    expect((outcome as Error).name).toBe("AbortError"); // coupée, pas traitée comme une session perdue
    expect(sessionOf(services)?.status).toBe("authenticated");
    expect(screen.queryByText(fr.auth.notice.expired)).toBeNull();
  });

  it("le 401 de l'ancienne entreprise arrive PENDANT la rotation : toujours pas de déconnexion", async () => {
    let releaseStale: (response: Response) => void = () => undefined;
    let releaseSwitch: () => void = () => undefined;
    server.api.on("GET", "/api/v1/company", () => new Promise<Response>((resolve) => {
      releaseStale = resolve;
    }));
    server.api.on("POST", COMPANY, () => new Promise<Response>((resolve) => {
      releaseSwitch = () => {
        server.current = BETA_ADMIN;
        resolve(json({ ...BETA_ADMIN, expires_at: "2026-12-12T20:00:00Z" }));
      };
    }));
    const services = renderApp(server.api, "/", "fr", testRoutes());
    await screen.findByRole("link", { name: "Clients" });
    const direct = services.api.http.GET("/api/v1/company").catch((error: unknown) => error);
    await waitFor(() => {
      expect(server.api.callsTo("GET", "/api/v1/company")).toHaveLength(1);
    });
    await switchTo(/Beta Services/);
    await waitFor(() => {
      expect(server.api.callsTo("POST", COMPANY)).toHaveLength(1);
    });
    releaseStale(problem(401, "session_expired")); // le serveur a déjà fait la rotation, la requête part avec l'ancien cookie
    expect(((await direct) as Error).name).toBe("AbortError");
    expect(sessionOf(services)?.status).toBe("authenticated");
    await act(async () => {
      releaseSwitch();
      await Promise.resolve();
    });
    expect(await screen.findByRole("button", { name: "Entreprise : Beta Services" })).toBeDefined();
    expect(screen.queryByText(fr.auth.notice.expired)).toBeNull();
  });

  it("une réponse de navigation d'une AUTRE entreprise est écartée, jamais rangée sous la mauvaise clé", async () => {
    server.api.on("GET", NAVIGATION, json(nav("beta", [VENTES]))); // le serveur répond pour une autre entreprise
    const services = renderApp(server.api, "/", "fr", testRoutes());
    expect(await screen.findByText(fr.shell.nav.failed, {}, { timeout: 5000 })).toBeDefined(); // après les relances
    expect(screen.queryByRole("link", { name: "Clients" })).toBeNull();
    expect(services.queryClient.getQueryData(["navigation", "acme"])).toBeUndefined();
  }, 8000);

  it("refus du serveur : session et entreprise inchangées, erreur expliquée, navigation relue", async () => {
    const services = renderApp(server.api, "/", "fr", testRoutes());
    await screen.findByRole("link", { name: "Clients" });
    server.api.on("POST", COMPANY, problem(403, "company_suspended"));
    await switchTo(/Beta Services/);
    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText(fr.shell.company.failed)).toBeDefined();
    expect(within(alert).getByText(fr.errors.codes.company_suspended)).toBeDefined();
    expect(screen.getByRole("button", { name: "Entreprise : Acme Logistique" })).toBeDefined();
    expect(services.api.csrf.get()).toBe("jeton-csrf-1");
    expect((sessionOf(services) as { me: { entreprise: { slug: string } } }).me.entreprise.slug).toBe("acme");
    await waitFor(() => {
      expect(server.api.callsTo("GET", NAVIGATION).length).toBeGreaterThanOrEqual(2); // interrompue puis relancée
    });
    expect(await screen.findByRole("link", { name: "Clients" })).toBeDefined();
  });

  it("panne réseau pendant le changement : même résultat qu'un refus", async () => {
    renderApp(server.api, "/", "fr", testRoutes());
    await screen.findByRole("link", { name: "Clients" });
    server.api.on("POST", COMPANY, () => {
      throw new TypeError("fetch failed");
    });
    await switchTo(/Beta Services/);
    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText(fr.errors.codes.network_error)).toBeDefined();
    expect(screen.getByRole("button", { name: "Entreprise : Acme Logistique" })).toBeDefined();
  });

  it("session perdue pendant le changement : retour à la connexion, une seule fois", async () => {
    renderApp(server.api, "/", "fr", testRoutes());
    await screen.findByRole("link", { name: "Clients" });
    server.api.on("POST", COMPANY, problem(401, "session_expired"));
    await switchTo(/Beta Services/);
    expect(await screen.findByText(fr.auth.notice.expired)).toBeDefined();
  });
});

describe("retour au premier plan (deux onglets)", () => {
  async function elapse(): Promise<void> {
    await act(async () => {
      vi.setSystemTime(Date.now() + 10_000);
      window.dispatchEvent(new Event("focus"));
      await Promise.resolve();
    });
  }

  beforeEach(() => {
    vi.useFakeTimers({ toFake: ["Date"] });
  });

  it("un autre onglet a changé d'entreprise : cet onglet se resynchronise", async () => {
    const services = renderApp(server.api, "/", "fr", testRoutes());
    fireEvent.click(await screen.findByRole("button", { name: "compteur 0" }));
    await screen.findByRole("link", { name: "Clients" });

    server.current = BETA_ADMIN; // l'autre onglet vient de changer d'entreprise (cookie partagé)
    await elapse();

    expect(await screen.findByRole("button", { name: "Entreprise : Beta Services" })).toBeDefined();
    expect(screen.getByRole("button", { name: "compteur 0" })).toBeDefined();
    await waitFor(() => {
      expect(screen.queryByRole("link", { name: "Clients" })).toBeNull();
    });
    expect(keys(services)).toEqual([JSON.stringify(["navigation", "beta"]), JSON.stringify(["session"])]);
    expect(services.api.csrf.get()).toBe("jeton-2"); // le jeton CSRF périmé est remplacé
  });

  it("même session : seul le jeton CSRF est renouvelé, rien n'est remonté", async () => {
    const services = renderApp(server.api, "/", "fr", testRoutes());
    fireEvent.click(await screen.findByRole("button", { name: "compteur 0" }));
    await screen.findByRole("button", { name: "compteur 1" });
    server.current = { ...ACME_ADMIN, csrf_token: "jeton-9" };
    await elapse();
    await waitFor(() => {
      expect(services.api.csrf.get()).toBe("jeton-9");
    });
    expect(screen.getByRole("button", { name: "compteur 1" })).toBeDefined(); // pas de remontage
    expect(server.api.callsTo("GET", NAVIGATION)).toHaveLength(1); // ni de relecture inutile
  });

  it("rôle ou droits modifiés : la session est mise à jour et la navigation relue", async () => {
    renderApp(server.api, "/", "fr", testRoutes());
    await screen.findByRole("link", { name: "Clients" });
    server.current = { ...ACME_ADMIN, role: "comptable", permissions: ["compta.view"] };
    server.api.on("GET", NAVIGATION, json(nav("acme", [])));
    await elapse();
    await waitFor(() => {
      expect(screen.queryByRole("link", { name: "Clients" })).toBeNull();
    });
    const menu = await openMenu(profileButton());
    expect(within(menu).getByText("Rôle : Comptable")).toBeDefined();
  });

  it("session expirée dans l'autre onglet : retour à la connexion avec le message", async () => {
    renderApp(server.api, "/", "fr", testRoutes());
    await screen.findByRole("link", { name: "Clients" });
    server.api.on("GET", ME, problem(401, "session_expired"));
    await elapse();
    expect(await screen.findByText(fr.auth.notice.expired)).toBeDefined();
  });

  it("déconnecté dans l'autre onglet : retour à la connexion", async () => {
    renderApp(server.api, "/", "fr", testRoutes());
    await screen.findByRole("link", { name: "Clients" });
    server.api.on("GET", ME, problem(401, "session_required"));
    await elapse();
    expect(await screen.findByRole("heading", { name: fr.auth.login.title })).toBeDefined();
  });

  it("une panne réseau à la relecture est ignorée : l'écran reste tel quel", async () => {
    renderApp(server.api, "/", "fr", testRoutes());
    await screen.findByRole("link", { name: "Clients" });
    server.api.on("GET", ME, () => {
      throw new TypeError("fetch failed");
    });
    await elapse();
    await waitFor(() => {
      expect(server.api.callsTo("GET", ME).length).toBeGreaterThanOrEqual(2);
    });
    expect(screen.getByRole("link", { name: "Clients" })).toBeDefined();
    expect(companyButton().textContent).toContain("Acme Logistique");
  });

  it("deux événements rapprochés (visibilité + focus) ne font qu'UNE relecture", async () => {
    renderApp(server.api, "/", "fr", testRoutes());
    await screen.findByRole("link", { name: "Clients" });
    await act(async () => {
      vi.setSystemTime(Date.now() + 10_000);
      document.dispatchEvent(new Event("visibilitychange"));
      window.dispatchEvent(new Event("focus"));
      window.dispatchEvent(new Event("focus"));
      await Promise.resolve();
    });
    await waitFor(() => {
      expect(server.api.callsTo("GET", ME)).toHaveLength(2);
    });
  });

  it("onglet masqué : aucune relecture", async () => {
    renderApp(server.api, "/", "fr", testRoutes());
    await screen.findByRole("link", { name: "Clients" });
    const original = Object.getOwnPropertyDescriptor(Document.prototype, "visibilityState");
    Object.defineProperty(document, "visibilityState", { configurable: true, get: () => "hidden" });
    try {
      await elapse();
      expect(server.api.callsTo("GET", ME)).toHaveLength(1);
    } finally {
      Reflect.deleteProperty(document, "visibilityState");
      if (original !== undefined) {
        Object.defineProperty(Document.prototype, "visibilityState", original);
      }
    }
  });

  it("après une déconnexion locale, plus aucune relecture", async () => {
    renderApp(server.api, "/", "fr", testRoutes());
    await screen.findByRole("link", { name: "Clients" });
    const menu = await openMenu(profileButton());
    fireEvent.click(within(menu).getByRole("menuitem", { name: fr.shell.profile.signOut }));
    await screen.findByRole("heading", { name: fr.auth.login.title });
    const before = server.api.callsTo("GET", ME).length;
    await elapse();
    expect(server.api.callsTo("GET", ME)).toHaveLength(before);
    expect(server.api.callsTo("POST", LOGOUT)).toHaveLength(1);
  });
});
