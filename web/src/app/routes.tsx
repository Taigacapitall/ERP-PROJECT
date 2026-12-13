import type { RouteObject } from "react-router";

import { Root } from "./Root";

import { CompanyPage } from "@/features/auth/pages/CompanyPage";
import { HomePage } from "@/features/auth/pages/HomePage";
import { LoginPage } from "@/features/auth/pages/LoginPage";
import { PasswordPage } from "@/features/auth/pages/PasswordPage";
import { RequireSession } from "@/features/auth/session/RequireSession";
import { PATHS } from "@/features/auth/session/state";
import { DemoPage } from "@/pages/DemoPage";
import { ErrorPage } from "@/pages/ErrorPage";
import { NotFoundPage } from "@/pages/NotFoundPage";


/** La page de démonstration d'E1 n'existe qu'en développement (contrôles visuels), hors navigation normale. */
const developmentRoutes: RouteObject[] = import.meta.env.DEV
  ? [{ path: "/design", element: <DemoPage /> }]
  : [];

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
      {
        element: <RequireSession page="app" />,
        children: [{ path: PATHS.home, element: <HomePage /> }],
      },
      ...developmentRoutes,
      { path: "*", element: <NotFoundPage /> },
    ],
  },
];
