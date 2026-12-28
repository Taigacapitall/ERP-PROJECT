// Faux serveur en mémoire : mêmes chemins, mêmes codes, mêmes formes que l'API réelle (schema.d.ts).
import { cleanup, render } from "@testing-library/react";
import type { RouteObject } from "react-router";

import type { components } from "@/api/schema";
import { App } from "@/app/App";
import { createServices, type Services } from "@/app/services";
import type { Language } from "@/i18n";

export type Me = components["schemas"]["MeOut"];

export interface Call {
  readonly method: string;
  readonly path: string;
  readonly headers: Headers;
  readonly body: unknown;
}

type Handler = (call: Call) => Response | Promise<Response>;

export function json(body: unknown, status = 200, headers: Record<string, string> = {}): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json", ...headers },
  });
}

export function problem(
  status: number,
  code: string,
  extra: Record<string, unknown> = {},
  headers: Record<string, string> = {},
): Response {
  return json({ code, status, title: "Titre technique", detail: "Détail technique", ...extra }, status, {
    ...headers,
    "Content-Type": "application/problem+json",
  });
}

const ACME = { id: "c1", slug: "acme", nom: "Acme Logistique", statut: "active" };
const BETA = { id: "c2", slug: "beta", nom: "Beta Services", statut: "active" };
export const COMPANIES = { ACME, BETA };

export function me(overrides: Partial<Me> = {}): Me {
  return {
    csrf_token: "jeton-csrf-1",
    entreprise: ACME,
    entreprises: [ACME],
    must_change_password: false,
    must_enroll_2fa: false,
    permissions: ["ventes.view", "ventes.create"],
    role: "lecteur",
    utilisateur: { id: "u1", email: "admin@dev.vorpal.test", nom: "Administrateur Acme" },
    ...overrides,
  };
}

export function sessionOut(from: Me) {
  return {
    csrf_token: from.csrf_token,
    entreprise: from.entreprise,
    expires_at: "2026-12-12T20:00:00Z",
    must_change_password: from.must_change_password,
    must_enroll_2fa: from.must_enroll_2fa,
    utilisateur: from.utilisateur,
  };
}

export function createFakeApi() {
  const handlers = new Map<string, Handler>();
  // La coquille lit la navigation après la connexion : sans modules par défaut (chaque test peut la remplacer).
  handlers.set("GET /api/v1/navigation", () => json({ modules: [] }));
  // F3 : l'accueil lit le tableau de bord ; sans droit sur les ventes par défaut (rien à afficher).
  handlers.set("GET /api/v1/dashboard", () =>
    json({ entreprise: "acme", periode: { code: "mois", du: "2026-12-01", au: "2026-12-27" }, ventes: null }),
  );
  const calls: Call[] = [];
  return {
    calls,
    /** Réponse fixe ou fonction ; chaque appel reçoit la requête et son corps JSON. */
    on(method: string, path: string, handler: Handler | Response) {
      handlers.set(`${method} ${path}`, typeof handler === "function" ? handler : () => handler.clone());
    },
    callsTo(method: string, path: string): Call[] {
      return calls.filter((call) => call.method === method && call.path === path);
    },
    fetch: async (request: Request): Promise<Response> => {
      const url = new URL(request.url);
      const body: unknown =
        request.method === "GET" ? null : await request.clone().json().catch(() => null);
      const call: Call = { method: request.method, path: url.pathname, headers: request.headers, body };
      calls.push(call);
      const handler = handlers.get(`${call.method} ${call.path}`);
      const answer = handler === undefined ? problem(404, "not_found") : handler(call);
      // Comme un vrai `fetch` : une requête abandonnée est rejetée, même si le serveur répond plus tard.
      return new Promise<Response>((resolve, reject) => {
        const abort = () => {
          reject(new DOMException("Aborted", "AbortError"));
        };
        if (request.signal.aborted) {
          abort();
          return;
        }
        request.signal.addEventListener("abort", abort, { once: true });
        Promise.resolve(answer).then(resolve, reject);
      });
    },
  };
}

export type FakeApi = ReturnType<typeof createFakeApi>;

export function renderApp(
  api: FakeApi,
  path = "/",
  language: Language = "fr",
  routes?: RouteObject[],
): Services {
  cleanup();
  const services = createServices({
    fetch: api.fetch,
    initialEntries: [path],
    language,
    ...(routes === undefined ? {} : { routes }),
  });
  render(<App {...services} />);
  return services;
}

export const PASSWORD = "Mot-de-passe-secret-2026!";
