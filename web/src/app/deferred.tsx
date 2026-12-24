import { Suspense, type ComponentType, type ReactElement } from "react";

import { ListLoading } from "@/features/ventes/components/ListStates";

/** Un écran chargé à la demande, avec son attente annoncée ; la coquille reste affichée autour. */
export function deferred(Screen: ComponentType): ReactElement {
  return (
    <Suspense fallback={<ListLoading />}>
      <Screen />
    </Suspense>
  );
}
