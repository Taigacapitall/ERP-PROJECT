import { Outlet } from "react-router";

import { SessionProvider } from "@/features/auth/session/SessionProvider";
import { OfflineStatus } from "@/offline/OfflineStatus";
import { QueueStatus } from "@/offline/queue/QueueStatus";
import { PwaBanners } from "@/pwa/PwaBanners";

/** Racine des routes : rien ne s'affiche avant que l'état de la session soit connu. */
export function Root() {
  return (
    <>
      <PwaBanners />
      <SessionProvider>
        <OfflineStatus />
        <QueueStatus />
        <Outlet />
      </SessionProvider>
    </>
  );
}
