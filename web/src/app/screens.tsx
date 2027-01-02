import type { ParseKeys } from "i18next";
import type { ReactElement } from "react";

import { PATHS } from "@/features/auth/session/state";
import { OfflineAware } from "@/offline/OfflineAware";
import { VENTES_PATHS } from "@/features/ventes/paths";
import { ACCOUNTING_PATHS } from "@/features/accounting/paths";
import { ACHATS_PATHS } from "@/features/achats/paths";
import { TRESORERIE_PATHS } from "@/features/tresorerie/paths";
import { DGI_PATHS } from "@/features/dgi/paths";
import { STOCK_PATHS } from "@/features/stock/paths";
import { IMPORT_PATHS } from "@/features/imports/paths";

import { deferred } from "./deferred";
import { DgiScreen } from "./lazy-dgi";
import { EntriesScreen, ReportsScreen, SetupScreen } from "./lazy-accounting";
import { DebtsScreen, PurchaseOrdersScreen, SupplierInvoicesScreen, SuppliersScreen } from "./lazy-achats";
import { TreasuryAccountsScreen, TreasuryMovementsScreen, TreasuryPayScreen } from "./lazy-tresorerie";
import { ImportsScreen } from "./lazy-imports";
import { AlertsScreen, CountsScreen, ItemsScreen, MovementsScreen } from "./lazy-stock";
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
  { path: VENTES_PATHS.customers, titleKey: "ventes.customers.title", element: <OfflineAware name="customers">{deferred(CustomersScreen)}</OfflineAware> },
  { path: VENTES_PATHS.payments, titleKey: "ventes.payments.title", element: <OfflineAware name="payments">{deferred(PaymentsScreen)}</OfflineAware> },
  { path: VENTES_PATHS.invoices, titleKey: "ventes.invoices.title", element: <OfflineAware name="invoices">{deferred(InvoicesScreen)}</OfflineAware> },
  { path: VENTES_PATHS.unpaid, titleKey: "ventes.unpaid.title", element: <OfflineAware name="unpaid">{deferred(UnpaidScreen)}</OfflineAware> },
  { path: TRESORERIE_PATHS.accounts, titleKey: "tresorerie.accounts.title", element: deferred(TreasuryAccountsScreen) },
  { path: TRESORERIE_PATHS.movements, titleKey: "tresorerie.movements.title", element: deferred(TreasuryMovementsScreen) },
  { path: TRESORERIE_PATHS.suppliers, titleKey: "tresorerie.suppliers.title", element: deferred(TreasuryPayScreen) },
  { path: ACHATS_PATHS.suppliers, titleKey: "achats.suppliers.title", element: deferred(SuppliersScreen) },
  { path: ACHATS_PATHS.orders, titleKey: "achats.orders.title", element: deferred(PurchaseOrdersScreen) },
  { path: ACHATS_PATHS.invoices, titleKey: "achats.invoices.title", element: deferred(SupplierInvoicesScreen) },
  { path: ACHATS_PATHS.debts, titleKey: "achats.debts.title", element: deferred(DebtsScreen) },
  { path: STOCK_PATHS.items, titleKey: "stock.items.title", element: deferred(ItemsScreen) },
  { path: STOCK_PATHS.movements, titleKey: "stock.movements.title", element: deferred(MovementsScreen) },
  { path: STOCK_PATHS.counts, titleKey: "stock.counts.title", element: deferred(CountsScreen) },
  { path: STOCK_PATHS.alerts, titleKey: "stock.alerts.title", element: deferred(AlertsScreen) },
  { path: ACCOUNTING_PATHS.entries, titleKey: "accounting.entries.title", element: deferred(EntriesScreen) },
  { path: ACCOUNTING_PATHS.reports, titleKey: "accounting.reports.title", element: deferred(ReportsScreen) },
  { path: ACCOUNTING_PATHS.setup, titleKey: "accounting.setup.title", element: deferred(SetupScreen) },
  { path: DGI_PATHS.certification, titleKey: "dgi.certification.title", element: deferred(DgiScreen) },
  { path: IMPORT_PATHS.home, titleKey: "imports.title", element: deferred(ImportsScreen) },
];

export const IMPLEMENTED_PATHS: ReadonlySet<string> = new Set(SCREENS.map((screen) => screen.path));

export interface ScreenHandle {
  readonly titleKey: TitleKey;
}
