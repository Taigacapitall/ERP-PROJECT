import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { I18nextProvider } from "react-i18next";

import { createApiClient } from "@/api/client";
import { ApiContext } from "@/app/api-context";
import { SessionContext } from "@/features/auth/session/context";
import { createI18n } from "@/i18n";

import { createFakeApi, me } from "../auth/fake-api";

export function harness(overrides: Parameters<typeof me>[0] = {}, onRequest?: (request: Request) => void) {
  const api = createFakeApi();
  const client = createApiClient({
    fetch: (request) => {
      onRequest?.(request);
      return api.fetch(request);
    },
    baseUrl: "http://localhost",
  });
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const i18n = createI18n("fr");
  const session = { me: me(overrides) };
  const wrapper = ({ children }: { readonly children: ReactNode }) => (
    <I18nextProvider i18n={i18n}>
      <QueryClientProvider client={queryClient}>
        <ApiContext.Provider value={client}>
          <SessionContext.Provider value={{ status: "authenticated", me: session.me }}>{children}</SessionContext.Provider>
        </ApiContext.Provider>
      </QueryClientProvider>
    </I18nextProvider>
  );
  return { api, client, session, wrapper };
}
