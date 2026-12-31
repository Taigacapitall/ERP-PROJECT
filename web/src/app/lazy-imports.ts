// L'écran d'import est chargé à la première visite.
import { lazy } from "react";

export const ImportsScreen = lazy(async () => ({
  default: (await import("@/features/imports/ImportsScreen")).ImportsScreen,
}));
