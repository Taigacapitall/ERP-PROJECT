import { useCallback, useRef } from "react";

import { newId, newIdempotencyKey } from "../ids";

export interface Intent {
  readonly id: string;
  readonly idempotencyKey: string;
}

/**
 * C-8 : même contenu = mêmes identifiant et clé (nouvel essai après coupure) ; contenu modifié = nouveaux.
 * Après un succès, appeler `done()`.
 */
export function useIntent() {
  const current = useRef<(Intent & { readonly signature: string }) | null>(null);
  const forPayload = useCallback((payload: unknown): Intent => {
    const signature = JSON.stringify(payload);
    if (current.current?.signature !== signature) {
      current.current = { signature, id: newId(), idempotencyKey: newIdempotencyKey() };
    }
    return { id: current.current.id, idempotencyKey: current.current.idempotencyKey };
  }, []);
  const done = useCallback(() => {
    current.current = null;
  }, []);
  return { forPayload, done };
}
