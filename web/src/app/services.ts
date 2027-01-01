import type { QueryClient } from "@tanstack/react-query";
import type { LocalStore, QueueStore } from "@vorpal/offline-core";
import type { i18n as I18n } from "i18next";
import { createBrowserRouter, createMemoryRouter, type RouteObject } from "react-router";

import { createApiClient, type ApiClient } from "@/api/client";
import { createCsrfStore } from "@/api/csrf";
import { signOutLocally } from "@/features/auth/session/actions";
import { createI18n, type Language } from "@/i18n";
import { createIdbStore } from "@/offline/idb";
import { createIdbQueueStore } from "@/offline/queue/idb";
import { createQueueService, type QueueService } from "@/offline/queue/service";
import { createOfflineService, type OfflineService } from "@/offline/service";

import { createQueryClient } from "./query";
import { routes } from "./routes";

export interface Services {
  readonly api: ApiClient;
  readonly queryClient: QueryClient;
  readonly i18n: I18n;
  readonly router: ReturnType<typeof createBrowserRouter>;
  readonly offline: OfflineService;
  readonly queue: QueueService;
}

export interface ServicesOptions {
  readonly fetch?: (request: Request) => Promise<Response>;
  readonly language?: Language;
  /** Routeur en mémoire (tests) ; absent : routeur du navigateur. */
  readonly initialEntries?: string[];
  /** Routes à la place de celles de l'application (tests de la coquille avec d'autres écrans). */
  readonly routes?: RouteObject[];
  /** J1 : stockage hors ligne ; `null` : désactivé. Absent : IndexedDB s'il existe. */
  readonly localStore?: LocalStore | null;
  /** J2 : file d'écriture ; `null` : désactivée. Absente : IndexedDB s'il existe. */
  readonly queueStore?: QueueStore | null;
}

/**
 * Assemble l'application : un seul endroit câble le jeton CSRF (en mémoire), le cache de requêtes et la
 * gestion GLOBALE de la session expirée (toute requête qui reçoit 401 `session_expired` ou `session_required`).
 */
export function createServices(options: ServicesOptions = {}): Services {
  const csrf = createCsrfStore();
  const queryClient = createQueryClient();
  const holder: { api: ApiClient | null; offline: OfflineService | null; queue: QueueService | null } = { api: null, offline: null, queue: null };
  const api = createApiClient({
    csrf,
    ...(options.fetch === undefined ? {} : { fetch: options.fetch }),
    onAccessRevoked: () => {
      holder.offline?.wipe();
    },
    onDeviceRevoked: () => {
      void holder.queue?.revoked();
    },
    onSessionExpired: (problem) => {
      if (holder.api !== null) {
        signOutLocally(queryClient, holder.api, problem.code === "session_expired" ? "expired" : "none");
      }
    },
  });
  holder.api = api;
  const defaultStore = typeof indexedDB === "undefined" ? null : createIdbStore(indexedDB);
  const offline = createOfflineService(api, queryClient, {
    store: options.localStore === undefined ? defaultStore : options.localStore,
  });
  holder.offline = offline;
  const defaultQueue = typeof indexedDB === "undefined" ? null : createIdbQueueStore(indexedDB);
  const queue = createQueueService(api, queryClient, options.queueStore === undefined ? defaultQueue : options.queueStore);
  holder.queue = queue;
  const appRoutes = options.routes ?? routes;
  return {
    api,
    offline,
    queryClient,
    queue,
    i18n: createI18n(options.language),
    router:
      options.initialEntries === undefined
        ? createBrowserRouter(appRoutes)
        : createMemoryRouter(appRoutes, { initialEntries: options.initialEntries }),
  };
}
