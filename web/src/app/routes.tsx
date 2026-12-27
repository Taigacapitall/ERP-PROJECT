import type { RouteObject } from "react-router";

import { Root } from "./Root";
import { SCREENS, type ScreenDef, type ScreenHandle } from "./screens";
import { AppShell } from "./shell/AppShell";
import { ContentError } from "./shell/ContentError";

import { CompanyPage } from "@/features/auth/pages/CompanyPage";
import { LoginPage } from "@/features/auth/pages/LoginPage";
import { PasswordPage } from "@/features/auth/pages/PasswordPage";
import { RequireSession } from "@/features/auth/session/RequireSession";
import { PATHS } from "@/features/auth/session/state";
import { SyncHistory } from "@/offline/queue/SyncHistory";
import { DemoPage } from "@/pages/DemoPage";
import { ErrorPage } from "@/pages/ErrorPage";
import { NotFoundPage } from "@/pages/NotFoundPage";


/** La page de démonstration d'E1 n'existe qu'en développement (contrôles visuels), hors navigation normale. */
const developmentRoutes: RouteObject[] = import.meta.env.DEV
  ? [{ path: "/design", element: <DemoPage /> }]
  : [];

/** Routes authentifiées : la coquille autour des écrans du registre (paramètre pour que les tests en fournissent d'autres). */
export function appRoutes(screens: readonly ScreenDef[]): RouteObject {
  return {
    element: <RequireSession page="app" />,
    children: [
      {
        element: <AppShell screens={screens} />,
        children: [{ path: "/synchronisation", element: <SyncHistory />, errorElement: <ContentError />, handle: { titleKey: "queue.history.title" } satisfies ScreenHandle }, ...screens.map((screen) => ({
          path: screen.path,
          element: screen.element,
          errorElement: <ContentError />,
          handle: { titleKey: screen.titleKey } satisfies ScreenHandle,
        }))],
      },
    ],
  };
}

export const routes: RouteObject[] = [
  {
    element: <Root />,
    errorElement: <ErrorPage />,
    children: [
      { path: PATHS.login, element: <LoginPage /> },
      {
        element: <RequireSession page="password" />,
        children: [{ path: PATHS.password, element: <PasswordPage /> }],
      },
      {
        element: <RequireSession page="company" />,
        children: [{ path: PATHS.company, element: <CompanyPage /> }],
      },
      appRoutes(SCREENS),
      ...developmentRoutes,
      { path: "*", element: <NotFoundPage /> },
    ],
  },
];
