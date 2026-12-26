import { lazy, Suspense, useState, type ReactNode } from "react";
import type { ListName } from "@vorpal/offline-core";

import { useCacheState, useOfflineMode, useOfflineService } from "./context";

const OfflineList = lazy(async () => ({ default: (await import("./OfflineList")).OfflineList }));

/**
 * Hors ligne, la liste en cache remplace l'écran. Un écran déjà ouvert reste monté mais masqué : une saisie en
 * cours n'est pas perdue. Ouvert hors ligne, l'écran en ligne n'est pas monté du tout.
 *
 * Une requête en panne ne suffit pas : navigateur en ligne, l'écran (avec son erreur et « Réessayer ») n'est
 * remplacé que si la liste est réellement en cache.
 */
export function OfflineAware({ name, children }: { readonly name: ListName; readonly children: ReactNode }) {
  const service = useOfflineService();
  const { disconnected, unreachable } = useOfflineMode();
  const cached = useCacheState()?.lists[name] !== undefined;
  const offline = service?.enabled === true && (disconnected || (unreachable && cached));
  const [mounted, setMounted] = useState(!offline);
  if (!offline && !mounted) setMounted(true);
  return (
    <>
      {mounted && (
        <div hidden={offline} className={offline ? undefined : "contents"}>
          {children}
        </div>
      )}
      {offline && (
        <Suspense fallback={null}>
          <OfflineList name={name} />
        </Suspense>
      )}
    </>
  );
}
