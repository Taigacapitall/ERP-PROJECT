import { useCallback, useSyncExternalStore } from "react";

const TICK_MS = 500;

/**
 * Secondes restantes avant `until` (horodatage en ms, `null` = aucun délai). Se met à jour deux fois par seconde
 * (la valeur affichée ne change qu'à la seconde) et ne tourne que tant qu'un délai existe. Horloge du navigateur.
 */
export function useCountdown(until: number | null): number {
  const subscribe = useCallback(
    (notify: () => void) => {
      if (until === null) {
        return () => undefined;
      }
      const timer = setInterval(notify, TICK_MS);
      return () => {
        clearInterval(timer);
      };
    },
    [until],
  );
  const snapshot = useCallback(
    () => (until === null ? 0 : Math.max(0, Math.ceil((until - Date.now()) / 1000))),
    [until],
  );
  return useSyncExternalStore(subscribe, snapshot, snapshot);
}

/** « m:ss » avec les chiffres de la langue (Intl) : 65 s donne « 1:05 ». */
export function formatCountdown(seconds: number, locale: string): string {
  const minutes = new Intl.NumberFormat(locale).format(Math.floor(seconds / 60));
  const rest = new Intl.NumberFormat(locale, { minimumIntegerDigits: 2 }).format(seconds % 60);
  return `${minutes}:${rest}`;
}
