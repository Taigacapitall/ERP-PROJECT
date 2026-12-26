// @vitest-environment jsdom
import { createMemoryStore, MAX_OFFLINE_MS, type CacheState, type LocalStore } from "@vorpal/offline-core";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "@/app/App";
import { createServices, type Services } from "@/app/services";
import { signOut } from "@/features/auth/session/actions";
import { SESSION_KEY, type SessionState } from "@/features/auth/session/state";
import { fr } from "@/i18n/locales/fr";

import { createFakeApi, json, me, problem, type FakeApi } from "../auth/fake-api";
import { installBench } from "../data-table/grid/bench";
import "../dom-shims";
import { installMatchMedia } from "../dom-shims";

const CUSTOMERS = "/api/v1/customers";
const ACME_ROW = {
  partner: { id: "k1", name: "Alpha SARL", partner_type: "client", nif: null, rccm: null, address: null },
  contacts: [],
  payment_terms: { days: 30, label: "30j" },
  preferred_currency: "USD",
  is_active: true,
  version: 1,
  etag: '"v1"',
  updated_at: "2026-12-01T10:00:00Z",
};

const ADMIN = me({ permissions: ["ventes.view", "ventes.create", "ventes.admin"] });

function onlineApi(): FakeApi {
  const api = createFakeApi();
  api.on("GET", "/api/v1/auth/me", json(ADMIN));
  api.on("GET", "/api/v1/auth/logout", json({}));
  api.on("POST", "/api/v1/auth/logout", new Response(null, { status: 204 }));
  api.on("GET", "/api/v1/changes", json({ items: [], next_cursor: "k", has_more: false }));
  api.on("GET", CUSTOMERS, json({ items: [ACME_ROW], next_cursor: null, has_more: false }));
  return api;
}

function offlineApi(): FakeApi {
  const api = createFakeApi();
  api.fetch = () => Promise.reject(new TypeError("fetch failed"));
  return api;
}

function start(api: FakeApi, store: LocalStore, path = "/ventes/clients"): Services {
  cleanup();
  const services = createServices({ fetch: api.fetch, initialEntries: [path], language: "fr", localStore: store });
  render(<App {...services} />);
  return services;
}

const state = async (store: LocalStore) => (await store.read()) as CacheState | null;

async function filled(): Promise<{ store: LocalStore; services: Services; api: FakeApi }> {
  const store = createMemoryStore();
  const api = onlineApi();
  const services = start(api, store);
  await waitFor(async () => {
    expect((await state(store))?.lists.customers?.rows).toHaveLength(1);
  });
  return { store, services, api };
}

let restore: () => void;
beforeEach(() => {
  installMatchMedia();
  const bench = installBench();
  restore = () => {
    bench.restore();
  };
});
afterEach(() => {
  cleanup();
  restore();
});

describe("J1 dans l'application", () => {
  it("met en cache la liste consultée, sans jeton ni adresse", async () => {
    const { store } = await filled();
    const text = JSON.stringify(await store.read());
    expect(text).toContain("Alpha SARL");
    expect(text).not.toContain(ADMIN.csrf_token);
    expect(text).not.toContain(ADMIN.utilisateur.email);
  });

  it("démarre hors ligne : liste lisible, bandeau, écritures désactivées", async () => {
    const { store } = await filled();
    start(offlineApi(), store);
    expect(await screen.findByText(fr.offline.banner)).toBeDefined();
    expect(await screen.findByText("Alpha SARL")).toBeDefined();
    expect(screen.getByRole("button", { name: fr.offline.actions.customers.create })).toHaveProperty("disabled", true);
    expect(screen.getByText(fr.offline.reason)).toBeDefined();
  });

  it("une liste jamais consultée le dit, sans afficher de zéro", async () => {
    const { store } = await filled();
    start(offlineApi(), store, "/ventes/paiements");
    expect(await screen.findByText(fr.offline.never)).toBeDefined();
  });

  it("au-delà de 12 heures : connexion exigée et cache effacé", async () => {
    const { store } = await filled();
    await store.update((current) => {
      const value = current as CacheState;
      return { ...value, snapshot: { ...value.snapshot, verifiedAt: Date.now() - MAX_OFFLINE_MS - 1000 } };
    });
    start(offlineApi(), store);
    expect(await screen.findByText(fr.offline.expired)).toBeDefined();
    await waitFor(async () => {
      expect(await state(store)).toBeNull();
    });
  });

  it("déconnexion : plus rien en cache", async () => {
    const { store, services, api } = await filled();
    await signOut(services.queryClient, services.api);
    expect(api.callsTo("POST", "/api/v1/auth/logout")).toHaveLength(1);
    await services.offline.settled();
    expect(await state(store)).toBeNull();
  });

  it.each([
    ["session perdue (401)", problem(401, "session_expired")],
    ["entreprise suspendue (403)", problem(403, "company_suspended")],
  ])("%s : effacement", async (_name, answer) => {
    const { store, services } = await filled();
    const api = onlineApi();
    api.on("GET", CUSTOMERS, answer);
    services.api.connection.set(true);
    start(api, store);
    await waitFor(async () => {
      expect((await state(store))?.lists.customers).toBeUndefined();
    });
  });

  it("autre utilisateur : rien du précédent ne subsiste", async () => {
    const { store } = await filled();
    const api = onlineApi();
    api.on("GET", "/api/v1/auth/me", json(me({ utilisateur: { id: "u2", email: "b@dev.vorpal.test", nom: "Bob" } })));
    api.on("GET", CUSTOMERS, json({ items: [], next_cursor: null, has_more: false }));
    start(api, store);
    await waitFor(async () => {
      expect((await state(store))?.scope.userId).toBe("u2");
    });
    expect(JSON.stringify(await store.read())).not.toContain("Alpha SARL");
  });

  it("stockage en panne : l'application fonctionne en ligne", async () => {
    const broken: LocalStore = {
      read: () => Promise.reject(new Error("x")),
      update: () => Promise.reject(new Error("x")),
      destroy: () => Promise.reject(new Error("x")),
    };
    start(onlineApi(), broken);
    expect(await screen.findByText("Alpha SARL")).toBeDefined();
  });

  it("retour du réseau : la session du serveur remplace l'instantané", async () => {
    const { store } = await filled();
    const api = onlineApi();
    const real = api.fetch;
    let down = true;
    api.fetch = (request) => (down ? Promise.reject(new TypeError("fetch failed")) : real(request));
    const services = start(api, store);
    await screen.findByText(fr.offline.banner);
    down = false;
    screen.getByRole("button", { name: fr.offline.retry }).click();
    await waitFor(() => {
      const session = services.queryClient.getQueryData<SessionState>(SESSION_KEY);
      expect(session?.status === "authenticated" && session.offline === undefined).toBe(true);
    });
    await waitFor(() => {
      expect(screen.queryByText(fr.offline.banner)).toBeNull();
    });
  });
});

describe("J1 : onglet resté ouvert", () => {
  it("la limite de 12 heures vaut aussi quand le réseau tombe en cours de session", async () => {
    const { services } = await filled();
    await services.offline.settled();
    const later = Date.now() + MAX_OFFLINE_MS + 1000;
    const clock = vi.spyOn(Date, "now").mockReturnValue(later);
    try {
      services.api.connection.set(false);
      await waitFor(() => {
        expect(services.queryClient.getQueryData<SessionState>(SESSION_KEY)?.status).toBe("anonymous");
      });
    } finally {
      clock.mockRestore();
    }
  });
});
