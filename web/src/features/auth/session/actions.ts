import type { QueryClient } from "@tanstack/react-query";

import type { ApiClient } from "@/api/client";
import { ApiProblem } from "@/api/problem";

import { SESSION_KEY, type AnonymousReason, type SessionState } from "./state";

const SESSION_LOST = new Set(["session_expired", "session_required"]);

export function isSessionLost(error: unknown): error is ApiProblem {
  return error instanceof ApiProblem && error.status === 401 && SESSION_LOST.has(error.code);
}

/** Session courante d'après le serveur : c'est `/auth/me` qui rend aussi le jeton CSRF après un rechargement. */
export async function fetchSession(api: ApiClient, signal?: AbortSignal): Promise<SessionState> {
  try {
    const { data } = await api.http.GET("/api/v1/auth/me", { signal });
    if (data === undefined) {
      throw new ApiProblem(200, "unexpected_response");
    }
    api.csrf.set(data.csrf_token);
    return { status: "authenticated", me: data };
  } catch (error) {
    if (isSessionLost(error)) {
      return { status: "anonymous", reason: error.code === "session_expired" ? "expired" : "none" };
    }
    throw error;
  }
}

/** Oublie tout ce qui appartient à la session précédente : cache, requêtes en vol et jeton CSRF. */
export function clearSessionScope(queryClient: QueryClient, api: ApiClient): void {
  api.csrf.set(null);
  void queryClient.cancelQueries();
  queryClient.removeQueries({ predicate: (query) => query.queryKey[0] !== SESSION_KEY[0] });
}

/** Passe à l'état déconnecté. Sans effet s'il l'est déjà : plusieurs 401 simultanés ne font qu'UNE redirection. */
export function signOutLocally(
  queryClient: QueryClient,
  api: ApiClient,
  reason: AnonymousReason = "none",
): void {
  const current = queryClient.getQueryData<SessionState>(SESSION_KEY);
  clearSessionScope(queryClient, api);
  if (current?.status === "anonymous") {
    return;
  }
  const next: SessionState = { status: "anonymous", reason };
  queryClient.setQueryData<SessionState>(SESSION_KEY, next);
}

/** Après une connexion ou un changement d'entreprise : vide le cache, enregistre le jeton CSRF, relit la session. */
export async function completeSignIn(
  queryClient: QueryClient,
  api: ApiClient,
  csrfToken: string,
): Promise<SessionState> {
  clearSessionScope(queryClient, api);
  api.csrf.set(csrfToken);
  const state = await fetchSession(api);
  queryClient.setQueryData<SessionState>(SESSION_KEY, state);
  return state;
}

/** Déconnexion serveur puis locale. Un 401 vaut déconnexion réussie ; toute autre erreur est relancée. */
export async function signOut(queryClient: QueryClient, api: ApiClient): Promise<void> {
  try {
    await api.http.POST("/api/v1/auth/logout");
  } catch (error) {
    if (!isSessionLost(error)) {
      throw error;
    }
  }
  signOutLocally(queryClient, api, "none");
}
