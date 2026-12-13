import { Outlet } from "react-router";

import { SessionProvider } from "@/features/auth/session/SessionProvider";

/** Racine des routes : rien ne s'affiche avant que l'état de la session soit connu. */
export function Root() {
  return (
    <SessionProvider>
      <Outlet />
    </SessionProvider>
  );
}
