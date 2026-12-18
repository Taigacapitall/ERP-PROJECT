import { useState } from "react";

import { useStableCallback } from "./use-stable-callback";

/** Sélection contrôlée (`selection` fournie) ou interne ; `onChange` est toujours appelé. */
export function useSelection(
  controlled: ReadonlySet<string> | undefined,
  onChange: ((selection: ReadonlySet<string>) => void) | undefined,
) {
  const [internal, setInternal] = useState<ReadonlySet<string>>(() => new Set());
  const selection = controlled ?? internal;
  const commit = useStableCallback((next: ReadonlySet<string>) => {
    if (controlled === undefined) setInternal(next);
    onChange?.(next);
  });
  return { selection, commit };
}
