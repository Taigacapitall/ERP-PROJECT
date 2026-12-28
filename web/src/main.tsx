import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

import { App } from "@/app/App";
import { createServices } from "@/app/services";
import { listenForInstall, watchServiceWorker } from "@/pwa/store";
import "@/styles/index.css";

const root = document.getElementById("root");
if (root === null) {
  throw new Error("missing_root_element");
}

if (import.meta.env.MODE === "desktop") {
  // J4 : importé à la demande, absent du démarrage de la PWA.
  const desktopRoot = createRoot(root);
  void import("@/desktop/start").then(({ startDesktop }) => startDesktop(desktopRoot));
} else {
  startWeb(root);
}

function startWeb(container: HTMLElement): void {
listenForInstall(window); // avant React : l'événement peut arriver très tôt
if (import.meta.env.PROD && "serviceWorker" in navigator) {
  watchServiceWorker(navigator.serviceWorker, () => {
    window.location.reload();
  }).catch(() => undefined); // sans worker, l'application fonctionne comme avant
}

createRoot(container).render(
  <StrictMode>
    <App {...createServices()} />
  </StrictMode>,
);
}
