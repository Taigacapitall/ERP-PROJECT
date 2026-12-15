import { useCallback, useSyncExternalStore } from "react";

/** Largeur à partir de laquelle la barre latérale est fixe ; en dessous, elle devient un tiroir. */
export const WIDE_BREAKPOINT_PX = 1024;
export const WIDE_QUERY = `(min-width:${String(WIDE_BREAKPOINT_PX)}px)`;

/** Vrai si la requête média correspond. Sans `matchMedia` (anciens environnements), on suppose l'écran large. */
export function useMediaQuery(query: string): boolean {
  const subscribe = useCallback(
    (onChange: () => void) => {
      if (typeof window.matchMedia !== "function") {
        return () => undefined;
      }
      const list = window.matchMedia(query);
      list.addEventListener("change", onChange);
      return () => {
        list.removeEventListener("change", onChange);
      };
    },
    [query],
  );
  const read = useCallback(
    () => (typeof window.matchMedia === "function" ? window.matchMedia(query).matches : true),
    [query],
  );
  return useSyncExternalStore(subscribe, read, () => true);
}
