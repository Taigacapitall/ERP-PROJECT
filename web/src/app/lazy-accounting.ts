// Les écrans Comptabilité sont chargés à la première visite.
import { lazy } from "react";

export const EntriesScreen = lazy(async () => ({
  default: (await import("@/features/accounting/EntriesScreen")).EntriesScreen,
}));
export const ReportsScreen = lazy(async () => ({
  default: (await import("@/features/accounting/ReportsScreen")).ReportsScreen,
}));
export const SetupScreen = lazy(async () => ({
  default: (await import("@/features/accounting/SetupScreen")).SetupScreen,
}));
