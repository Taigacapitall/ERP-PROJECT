// Les écrans Stock sont chargés à la première visite.
import { lazy } from "react";

export const ItemsScreen = lazy(async () => ({
  default: (await import("@/features/stock/ItemsScreen")).ItemsScreen,
}));
export const MovementsScreen = lazy(async () => ({
  default: (await import("@/features/stock/MovementsScreen")).MovementsScreen,
}));
export const CountsScreen = lazy(async () => ({
  default: (await import("@/features/stock/CountsScreen")).CountsScreen,
}));
export const AlertsScreen = lazy(async () => ({
  default: (await import("@/features/stock/AlertsScreen")).AlertsScreen,
}));
