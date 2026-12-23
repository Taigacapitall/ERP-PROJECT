import { useEffect, useState } from "react";

export const SEARCH_DELAY_MS = 300;

export function useDebounced<T>(value: T, delay: number = SEARCH_DELAY_MS): T {
  const [settled, setSettled] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => {
      setSettled(value);
    }, delay);
    return () => {
      clearTimeout(timer);
    };
  }, [value, delay]);
  return settled;
}
