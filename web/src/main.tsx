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

listenForInstall(window); // avant React : l'événement peut arriver très tôt
if (import.meta.env.PROD && "serviceWorker" in navigator) {
  watchServiceWorker(navigator.serviceWorker, () => {
    window.location.reload();
  }).catch(() => undefined); // sans worker, l'application fonctionne comme avant
}

createRoot(root).render(
  <StrictMode>
    <App {...createServices()} />
  </StrictMode>,
);
