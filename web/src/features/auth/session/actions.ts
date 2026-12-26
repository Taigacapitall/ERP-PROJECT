import type { QueryClient } from "@tanstack/react-query";

import type { ApiClient } from "@/api/client";
import { ApiProblem } from "@/api/problem";
import { sessionViewStore } from "@/components/data-table/views/local-store";

import { SESSION_KEY, type AnonymousReason, type Me, type SessionState } from "./state";

/** Tout le cache sauf la session elle-même. */
const notSession = (query: { readonly queryKey: readonly unknown[] }): boolean =>
  query.queryKey[0] !== SESSION_KEY[0];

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
  api.abortInFlight(); // y compris les appels hors cache : leur réponse tardive n'arrivera nulle part
  void queryClient.cancelQueries();
  queryClient.removeQueries({ predicate: notSession });
}

/** C-12 : les vues enregistrées (elles peuvent contenir des noms de clients) ne survivent pas à la session. */
function forgetViews(me: Me): void {
  for (const company of me.entreprises) {
    void sessionViewStore.clear({ entreprise: company.id, utilisateur: me.utilisateur.id });
  }
}

/** Passe à l'état déconnecté. Sans effet s'il l'est déjà : plusieurs 401 simultanés ne font qu'UNE redirection. */
export function signOutLocally(
  queryClient: QueryClient,
  api: ApiClient,
  reason: AnonymousReason = "none",
): void {
  const current = queryClient.getQueryData<SessionState>(SESSION_KEY);
  if (current?.status === "anonymous") {
    clearSessionScope(queryClient, api);
    return;
  }
  // L'état « déconnecté » est posé AVANT le nettoyage : les écrans de la session se démontent sans que leurs
  // requêtes, vidées du cache, soient relancées sans session (sinon une entrée de cache renaît après la déconnexion).
  if (current?.status === "authenticated") {
    forgetViews(current.me);
  }
  const next: SessionState = { status: "anonymous", reason };
  queryClient.setQueryData<SessionState>(SESSION_KEY, next);
  clearSessionScope(queryClient, api);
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

/**
 * Change l'entreprise de la session (E3), sans qu'aucun état de l'entreprise précédente survive.
 *
 * Les requêtes en vol sont coupées AVANT l'appel : le serveur révoque l'ancienne session à la rotation, une
 * requête partie avant mais traitée après recevrait 401 et déconnecterait l'utilisateur. Si le serveur refuse
 * (entreprise suspendue, accès retiré), la session et l'entreprise courantes restent inchangées : on relance
 * seulement ce qui a été interrompu. Une session perdue pendant l'appel est déjà traitée par le gestionnaire global.
 */
export async function selectCompany(
  queryClient: QueryClient,
  api: ApiClient,
  slug: string,
): Promise<SessionState> {
  await queryClient.cancelQueries({ predicate: notSession });
  api.abortInFlight();
  try {
    const { data } = await api.http.POST("/api/v1/auth/company", { body: { entreprise: slug } });
    if (data === undefined) {
      throw new ApiProblem(200, "unexpected_response");
    }
    api.csrf.set(data.csrf_token);
    const state = await fetchSession(api);
    if (state.status === "anonymous") {
      signOutLocally(queryClient, api, state.reason);
      return state;
    }
    // Un seul instant : la nouvelle session est posée, puis TOUT le cache de l'entreprise précédente est vidé
    // (requêtes relancées par erreur comprises). Les écrans voient donc la nouvelle entreprise, jamais un mélange.
    queryClient.setQueryData<SessionState>(SESSION_KEY, state);
    clearSessionScope(queryClient, api);
    api.csrf.set(state.me.csrf_token);
    return state;
  } catch (error) {
    if (!isSessionLost(error)) {
      void queryClient.invalidateQueries({ predicate: notSession });
    }
    throw error;
  }
}

function sameRights(a: Me, b: Me): boolean {
  return (
    a.role === b.role &&
    a.permissions.length === b.permissions.length &&
    a.permissions.every((permission, index) => permission === b.permissions[index])
  );
}

/**
 * Relit la session au retour au premier plan (E3). Le cookie est partagé entre les onglets : un autre onglet a pu
 * changer d'entreprise, de compte ou se déconnecter, et le jeton CSRF gardé ici est alors périmé.
 *
 * - session perdue : déconnexion locale (déjà faite par le gestionnaire global, sans effet répété) ;
 * - autre utilisateur ou autre entreprise : même nettoyage qu'un changement d'entreprise ;
 * - mêmes utilisateur et entreprise : seul le jeton CSRF est renouvelé ; rôle ou droits changés : la session est
 *   mise à jour et la navigation relue ;
 * - panne réseau : ignorée, l'état affiché reste celui d'avant.
 */
export async function revalidateSession(queryClient: QueryClient, api: ApiClient): Promise<void> {
  const current = queryClient.getQueryData<SessionState>(SESSION_KEY);
  if (current?.status !== "authenticated") {
    return;
  }
  let next: SessionState;
  try {
    next = await fetchSession(api);
  } catch {
    return;
  }
  const after = queryClient.getQueryData<SessionState>(SESSION_KEY);
  if (after !== current) {
    return; // la session a changé pendant la lecture (changement local, déconnexion) : cette lecture est périmée
  }
  if (current.offline !== undefined && next.status === "authenticated") {
    // J1 : retour en ligne, la session du serveur remplace l'instantané local.
    clearSessionScope(queryClient, api);
    api.csrf.set(next.me.csrf_token);
    queryClient.setQueryData<SessionState>(SESSION_KEY, next);
    return;
  }
  if (next.status === "anonymous") {
    signOutLocally(queryClient, api, next.reason);
    return;
  }
  const before = current.me;
  if (
    next.me.utilisateur.id !== before.utilisateur.id ||
    next.me.entreprise?.id !== before.entreprise?.id
  ) {
    if (next.me.utilisateur.id !== before.utilisateur.id) {
      forgetViews(before);
    }
    clearSessionScope(queryClient, api);
    api.csrf.set(next.me.csrf_token);
    queryClient.setQueryData<SessionState>(SESSION_KEY, next);
    return;
  }
  if (!sameRights(before, next.me)) {
    queryClient.setQueryData<SessionState>(SESSION_KEY, next);
    void queryClient.invalidateQueries({ predicate: notSession });
  }
}
