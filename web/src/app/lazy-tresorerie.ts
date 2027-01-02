// Les écrans Trésorerie sont chargés à la première visite.
import { lazy } from "react";

export const TreasuryAccountsScreen = lazy(async () => ({ default: (await import("@/features/tresorerie/AccountsScreen")).AccountsScreen }));
export const TreasuryMovementsScreen = lazy(async () => ({ default: (await import("@/features/tresorerie/MovementsScreen")).MovementsScreen }));
export const TreasuryPayScreen = lazy(async () => ({ default: (await import("@/features/tresorerie/PayScreen")).PayScreen }));
