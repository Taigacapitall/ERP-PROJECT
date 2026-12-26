import { QueryClientProvider, type QueryClient } from "@tanstack/react-query";
import type { i18n } from "i18next";
import { I18nextProvider } from "react-i18next";
import { RouterProvider, type createBrowserRouter } from "react-router";

import type { ApiClient } from "@/api/client";
import { OfflineContext } from "@/offline/context";
import type { OfflineService } from "@/offline/service";

import { ApiContext } from "./api-context";

export interface AppProps {
  readonly api: ApiClient;
  readonly queryClient: QueryClient;
  readonly i18n: i18n;
  readonly router: ReturnType<typeof createBrowserRouter>;
  readonly offline?: OfflineService;
}

export function App({ api, queryClient, i18n, router, offline }: AppProps) {
  return (
    <I18nextProvider i18n={i18n}>
      <ApiContext value={api}>
        <QueryClientProvider client={queryClient}>
          <OfflineContext value={offline ?? null}>
            <RouterProvider router={router} />
          </OfflineContext>
        </QueryClientProvider>
      </ApiContext>
    </I18nextProvider>
  );
}
