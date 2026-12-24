import type { ParseKeys } from "i18next";
import type { ReactElement } from "react";

import { PATHS } from "@/features/auth/session/state";
import { VENTES_PATHS } from "@/features/ventes/paths";

import { deferred } from "./deferred";
import { CustomersScreen, InvoicesScreen, PaymentsScreen, UnpaidScreen } from "./lazy-ventes";
import { HomeScreen } from "./screens/HomeScreen";

/** Clé de titre d'écran : par convention une clé qui finit par `.title` (ex. `shell.home.title`). */
export type TitleKey = Extract<ParseKeys, `${string}.title`>;

export interface ScreenDef {
  readonly path: string;
  /** Clé i18n du titre (en-tête de page, `document.title`, annonce au lecteur d'écran). */
  readonly titleKey: TitleKey;
  readonly element: ReactElement;
}

/**
 * REGISTRE des écrans réellement implémentés : l'unique source des routes de la coquille ET de ce que la
 * navigation peut afficher. Une entrée du catalogue dont la route n'est pas ici n'est pas montrée (rien qui mène à
 * une fonction inexistante). Chaque brique d'écrans (E4...) ajoute ses lignes ici, pas ailleurs.
 */
export const SCREENS: readonly ScreenDef[] = [
  { path: PATHS.home, titleKey: "shell.home.title", element: <HomeScreen /> },
  { path: VENTES_PATHS.customers, titleKey: "ventes.customers.title", element: deferred(CustomersScreen) },
  { path: VENTES_PATHS.payments, titleKey: "ventes.payments.title", element: deferred(PaymentsScreen) },
  { path: VENTES_PATHS.invoices, titleKey: "ventes.invoices.title", element: deferred(InvoicesScreen) },
  { path: VENTES_PATHS.unpaid, titleKey: "ventes.unpaid.title", element: deferred(UnpaidScreen) },
];

export const IMPLEMENTED_PATHS: ReadonlySet<string> = new Set(SCREENS.map((screen) => screen.path));

export interface ScreenHandle {
  readonly titleKey: TitleKey;
}
