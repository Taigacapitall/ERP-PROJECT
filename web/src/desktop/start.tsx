// Démarrage du bureau : aucun service worker, aucune invite d'installation (J4-2).
import { StrictMode } from "react";
import type { Root } from "react-dom/client";

import { App } from "@/app/App";
import { createServices } from "@/app/services";
import { createI18n } from "@/i18n";

import { LICENCE_CHANGED } from "./events";
import { LicenceBar } from "./LicenceBar";
import { createDesktopCache, createDesktopFetch, createDesktopQueue, type DesktopStatus, type Invoke } from "./bridge";

declare global {
  interface Window {
    readonly __TAURI_INTERNALS__?: { readonly invoke: Invoke };
  }
}

export async function startDesktop(root: Root): Promise<void> {
  const tauri = window.__TAURI_INTERNALS__;
  if (tauri === undefined) throw new Error("desktop_bridge_missing");
  const invoke: Invoke = (command, args) => tauri.invoke(command, args);
  const status = (await invoke("desktop_status")) as DesktopStatus;
  if (status.code !== "ok") {
    // Fermé par défaut : sans base chiffrée lisible, l'application ne démarre pas et n'efface rien.
    const i18n = createI18n();
    root.render(
      <main className="mx-auto flex max-w-xl flex-col gap-3 p-6">
        <h1 className="font-titre text-t-h2 text-titre">{i18n.t("desktop.title")}</h1>
        <p role="alert">{i18n.t(`desktop.${status.code}`)}</p>
        <p className="break-all text-t-legende text-legende">{status.detail}</p>
      </main>,
    );
    return;
  }
  const services = createServices({
    fetch: async (request) => {
      const response = await createDesktopFetch(invoke)(request);
      // Connexion, changement d'entreprise ou refus : la licence a pu changer côté Rust.
      if (request.method !== "GET") window.dispatchEvent(new Event(LICENCE_CHANGED));
      return response;
    },
    localStore: createDesktopCache(invoke),
    queueStore: createDesktopQueue(invoke),
  });
  root.render(
    <StrictMode>
      <LicenceBar invoke={invoke} i18n={services.i18n} />
      <App {...services} />
    </StrictMode>,
  );
}
