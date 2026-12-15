// Décor commun des tests de la coquille : serveur simulé, écrans de test, routes.
import { useState } from "react";
import { createMemoryRouter, type RouteObject } from "react-router";

import { appRoutes } from "@/app/routes";
import { Root } from "@/app/Root";
import type { ScreenDef } from "@/app/screens";
import { LoginPage } from "@/features/auth/pages/LoginPage";

import { COMPANIES, createFakeApi, json, me, sessionOut, type FakeApi } from "../auth/fake-api";

export const ME = "/api/v1/auth/me";
export const NAVIGATION = "/api/v1/navigation";
export const COMPANY = "/api/v1/auth/company";
export const LOGOUT = "/api/v1/auth/logout";

export type Me = ReturnType<typeof me>;

export const VENTES = {
  id: "ventes",
  label: { fr: "Ventes", en: "Sales" },
  maturity: "beta" as const,
  items: [
    { route: "/ventes/clients", label: { fr: "Clients", en: "Customers" } },
    { route: "/ventes/devis", label: { fr: "Devis", en: "Quotes" } },
  ],
};

export function nav(slug: string, modules: unknown[] = []) {
  return { entreprise: slug, modules };
}

/** Écran de test avec un état local : prouve qu'un changement d'entreprise remonte le contenu. */
function Counter() {
  const [count, setCount] = useState(0);
  return (
    <button
      type="button"
      onClick={() => {
        setCount(count + 1);
      }}
    >{`compteur ${String(count)}`}</button>
  );
}

function Clients() {
  return <p>Écran clients</p>;
}

function Broken(): never {
  throw new Error("écran en panne");
}

export const TEST_SCREENS: readonly ScreenDef[] = [
  { path: "/", titleKey: "shell.home.title", element: <Counter /> },
  { path: "/ventes/clients", titleKey: "auth.company.title", element: <Clients /> },
  { path: "/panne", titleKey: "auth.password.title", element: <Broken /> },
];

export function testRoutes(screens: readonly ScreenDef[] = TEST_SCREENS): RouteObject[] {
  return [
    {
      element: <Root />,
      children: [{ path: "/connexion", element: <LoginPage /> }, appRoutes(screens)],
    },
  ];
}

export { createMemoryRouter };

export const ACME_ADMIN = me({
  entreprise: COMPANIES.ACME,
  entreprises: [COMPANIES.ACME, COMPANIES.BETA],
  role: "lecteur",
  csrf_token: "jeton-csrf-1",
});

export const BETA_ADMIN = me({
  entreprise: COMPANIES.BETA,
  entreprises: [COMPANIES.ACME, COMPANIES.BETA],
  role: "administrateur",
  csrf_token: "jeton-2",
});

export interface Server {
  readonly api: FakeApi;
  /** Session que le serveur rend à `/auth/me` ; la changer simule un autre onglet. */
  current: Me;
}

/** Serveur simulé : `/auth/me` rend `current`, la navigation suit l'entreprise de `current`, le changement l'applique. */
export function createServer(start: Me = ACME_ADMIN): Server {
  const api = createFakeApi();
  const server: Server = { api, current: start };
  api.on("GET", ME, () => json(server.current));
  api.on("GET", NAVIGATION, () =>
    json(nav(server.current.entreprise?.slug ?? "", server.current.entreprise?.slug === "acme" ? [VENTES] : [])),
  );
  api.on("POST", COMPANY, (call) => {
    const slug = (call.body as { entreprise: string }).entreprise;
    server.current = slug === "beta" ? BETA_ADMIN : ACME_ADMIN;
    return json(sessionOut(server.current));
  });
  api.on("POST", LOGOUT, new Response(null, { status: 204 }));
  return server;
}
