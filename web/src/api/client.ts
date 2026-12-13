import createClient, { type Middleware } from "openapi-fetch";

import { createCsrfStore, type CsrfStore } from "./csrf";
import { ApiProblem, problemFromResponse } from "./problem";
import type { paths } from "./schema";

const SAFE_METHODS = new Set(["GET", "HEAD", "OPTIONS"]);
const SESSION_LOST = new Set(["session_expired", "session_required"]);

export interface ApiClientOptions {
  readonly baseUrl?: string;
  readonly fetch?: (request: Request) => Promise<Response>;
  readonly csrf?: CsrfStore;
  /** Appelé quand la session est perdue (401 `session_expired` ou `session_required`), avec l'erreur reçue. */
  readonly onSessionExpired?: (problem: ApiProblem) => void;
}

/**
 * Client typé depuis l'OpenAPI. Toute réponse non réussie et toute panne réseau sont levées en
 * `ApiProblem` : un appel qui retourne a réussi.
 */
export function createApiClient(options: ApiClientOptions = {}) {
  const csrf = options.csrf ?? createCsrfStore();
  const client = createClient<paths>({
    baseUrl: options.baseUrl ?? window.location.origin,
    credentials: "include",
    // `fetch` est lu à chaque appel : les tests peuvent le remplacer.
    fetch: options.fetch ?? ((request) => globalThis.fetch(request)),
  });

  const contract: Middleware = {
    onRequest({ request }) {
      const token = csrf.get();
      if (token !== null && !SAFE_METHODS.has(request.method)) {
        request.headers.set("X-CSRF-Token", token);
      }
      return request;
    },
    async onResponse({ response }) {
      if (response.ok) {
        return response;
      }
      const problem = await problemFromResponse(response);
      if (problem.status === 401 && SESSION_LOST.has(problem.code)) {
        csrf.set(null);
        options.onSessionExpired?.(problem);
      }
      throw problem;
    },
    onError({ error }) {
      // Une annulation volontaire (navigation, nouvelle recherche) n'est pas une panne.
      if (error instanceof Error && error.name === "AbortError") {
        return error;
      }
      return new ApiProblem(0, "network_error");
    },
  };
  client.use(contract);

  return { http: client, csrf };
}

export type ApiClient = ReturnType<typeof createApiClient>;
