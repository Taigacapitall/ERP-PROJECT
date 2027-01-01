import createClient, { type Middleware } from "openapi-fetch";

import { createConnectionStore, type ConnectionStore } from "./connection";
import { createCsrfStore, type CsrfStore } from "./csrf";
import { ApiProblem, problemFromResponse } from "./problem";
import type { paths } from "./schema";

const SAFE_METHODS = new Set(["GET", "HEAD", "OPTIONS"]);
const SESSION_LOST = new Set(["session_expired", "session_required"]);
/** J1 : l'accès à l'entreprise est retiré (suspension, archivage). */
const ACCESS_REVOKED = new Set(["company_suspended", "company_archived", "company_not_active"]);
/** J1 : une passerelle qui n'atteint pas l'API n'est pas une réponse du serveur. */
const GATEWAY_FAILURES = new Set([502, 504]);

export interface ApiClientOptions {
  readonly baseUrl?: string;
  readonly fetch?: (request: Request) => Promise<Response>;
  readonly csrf?: CsrfStore;
  /** Appelé quand la session est perdue (401 `session_expired` ou `session_required`), avec l'erreur reçue. */
  readonly onSessionExpired?: (problem: ApiProblem) => void;
  /** J1 : appelé sur 403 `company_suspended`, `company_archived` ou `company_not_active`. */
  readonly onAccessRevoked?: () => void;
  /** Appelé sur 403 `device_revoked`, AVANT la fermeture de la session (son propriétaire est encore connu). */
  readonly onDeviceRevoked?: () => void;
  /** État de la connexion (E3) : alimenté par les réponses et les pannes réseau. Créé s'il est absent. */
  readonly connection?: ConnectionStore;
}

/** Annulation volontaire, reconnue par son nom (une `DOMException` n'est pas toujours une `Error` selon le contexte). */
function isAbort(error: unknown): boolean {
  return typeof error === "object" && error !== null && "name" in error && error.name === "AbortError";
}

/**
 * Client typé depuis l'OpenAPI. Toute réponse non réussie et toute panne réseau sont levées en
 * `ApiProblem` : un appel qui retourne a réussi.
 */
export function createApiClient(options: ApiClientOptions = {}) {
  const csrf = options.csrf ?? createCsrfStore();
  const connection = options.connection ?? createConnectionStore();
  // Portée des requêtes de la session courante (E3) : l'abandonner coupe toutes les requêtes en vol, dont la
  // réponse n'atteint alors ni le cache ni la gestion d'expiration (une requête de l'entreprise précédente qui
  // arrive après la rotation de session recevrait un 401 et déconnecterait l'utilisateur à tort).
  let scope = new AbortController();
  const abortInFlight = () => {
    scope.abort();
    scope = new AbortController();
  };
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
      return new Request(request, { signal: AbortSignal.any([request.signal, scope.signal]) });
    },
    async onResponse({ response }) {
      connection.set(!GATEWAY_FAILURES.has(response.status)); // le serveur a répondu, même par une erreur
      if (response.ok) {
        return response;
      }
      const problem = await problemFromResponse(response);
      if (problem.status === 401 && SESSION_LOST.has(problem.code)) {
        csrf.set(null);
        options.onSessionExpired?.(problem);
      }
      if (problem.status === 403 && ACCESS_REVOKED.has(problem.code)) {
        options.onAccessRevoked?.();
      }
      if (problem.status === 403 && problem.code === "device_revoked") {
        options.onDeviceRevoked?.();
        if (csrf.get() !== null) {
          csrf.set(null);
          options.onSessionExpired?.(problem);
        }
      }
      throw problem;
    },
    onError({ error }) {
      // Une annulation volontaire (navigation, nouvelle recherche) n'est pas une panne.
      if (isAbort(error)) {
        // openapi-fetch exige une `Error` : une `DOMException` d'un autre contexte n'en est pas une, on la normalise.
        return error instanceof Error ? error : Object.assign(new Error(), { name: "AbortError" });
      }
      connection.set(false);
      return new ApiProblem(0, "network_error");
    },
  };
  client.use(contract);

  return { http: client, csrf, connection, abortInFlight };
}

export type ApiClient = ReturnType<typeof createApiClient>;
