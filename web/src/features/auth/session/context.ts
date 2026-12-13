import { createContext, useContext } from "react";

import type { SessionState } from "./state";

export const SessionContext = createContext<SessionState | null>(null);

export function useSession(): SessionState {
  const state = useContext(SessionContext);
  if (state === null) {
    throw new Error("missing_session_context");
  }
  return state;
}
