import { useCallback, useLayoutEffect, useRef } from "react";

/** Une fonction d'identité stable qui appelle toujours la dernière version : les lignes mémoïsées ne se refont pas. */
export function useStableCallback<Args extends unknown[], Result>(
  callback: (...args: Args) => Result,
): (...args: Args) => Result {
  const latest = useRef(callback);
  useLayoutEffect(() => {
    latest.current = callback;
  });
  return useCallback((...args: Args) => latest.current(...args), []);
}
