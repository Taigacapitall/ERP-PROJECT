import { fileURLToPath, URL } from "node:url";

import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

import { vorpalPwa } from "./pwa/vite-plugin";

// En développement, le navigateur parle à Vite, qui relaie vers l'API : même origine, donc
// cookies de session sans CORS (même disposition qu'en production derrière un seul domaine).
const apiUrl = process.env.VORPAL_API_URL ?? "http://127.0.0.1:8000";
const proxy = { "/api": apiUrl, "/healthz": apiUrl, "/readyz": apiUrl };
// Port du serveur de développement (5173 par défaut) ; les parcours de bout en bout en prennent un autre.
const webPort = Number(process.env.VORPAL_WEB_PORT ?? "5173");

export default defineConfig(({ mode }) => ({
  // J4 : le bureau n'a pas de service worker et se construit à part.
  plugins: [react(), tailwindcss(), ...(mode === "desktop" ? [] : [vorpalPwa()])],
  resolve: {
    alias: {
      "@": fileURLToPath(new URL("./src", import.meta.url)),
      "@vorpal/offline-core": fileURLToPath(new URL("./packages/offline-core/src/index.ts", import.meta.url)),
    },
  },
  server: { host: "127.0.0.1", port: webPort, strictPort: true, proxy },
  preview: { host: "127.0.0.1", port: 4173, strictPort: true, proxy },
  // E3 : Radix (menus, tiroir) fait passer le bundle au-dessus de 500 kB ; seuil relevé, à relire avec le découpage (E5).
  build: { sourcemap: false, chunkSizeWarningLimit: 650, outDir: mode === "desktop" ? "dist-desktop" : "dist" },
  test: {
    environment: "node",
    include: ["tests/**/*.test.{ts,tsx}"],
    restoreMocks: true,
    unstubGlobals: true,
    testTimeout: 15000,
  },
}));
