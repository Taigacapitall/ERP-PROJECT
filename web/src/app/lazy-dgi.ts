// L'écran DGI (simulateur) est chargé à la première visite.
import { lazy } from "react";

export const DgiScreen = lazy(async () => ({
  default: (await import("@/features/dgi/DgiScreen")).DgiScreen,
}));
