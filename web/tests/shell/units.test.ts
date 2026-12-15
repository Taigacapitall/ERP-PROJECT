import { describe, expect, it, vi } from "vitest";

import { createApiClient } from "@/api/client";
import { createConnectionStore } from "@/api/connection";
import { displayableModules, type NavigationData } from "@/app/navigation/useNavigation";
import { initialsOf } from "@/lib/initials";
import { pickLabel } from "@/lib/labels";
import { SCREENS, IMPLEMENTED_PATHS } from "@/app/screens";
import { routes } from "@/app/routes";
import { matchRoutes } from "react-router";
import { en } from "@/i18n/locales/en";
import { fr } from "@/i18n/locales/fr";

import { sourceFiles } from "../files";

describe("initiales", () => {
  it.each([
    ["Josh Mukendi", "JM"],
    ["josh", "J"],
    ["  Marie-Claire  Ilunga ", "MI"],
    ["Jean de la Fontaine", "JF"],
    ["Éloïse Ndaye", "ÉN"],
    ["李 雷", "李雷"],
    ["Dr. O’Neil", "DO"],
    ["1234 !!", ""],
    ["😀 Paul 🎉", "P"],
    ["", ""],
  ])("%s -> %s", (name, expected) => {
    expect(initialsOf(name)).toBe(expected);
  });
});

describe("libellés du catalogue", () => {
  const labels = { fr: "Clients", en: "Customers" };
  it("langue de l'interface, repli français", () => {
    expect(pickLabel(labels, "en")).toBe("Customers");
    expect(pickLabel(labels, "en-GB")).toBe("Customers");
    expect(pickLabel(labels, "fr")).toBe("Clients");
    expect(pickLabel(labels, undefined)).toBe("Clients");
    expect(pickLabel(labels, "sw")).toBe("Clients");
  });
});

describe("navigation affichable", () => {
  const data: NavigationData = {
    entreprise: "acme",
    modules: [
      {
        id: "ventes",
        label: { fr: "Ventes", en: "Sales" },
        maturity: "beta",
        items: [
          { route: "/ventes/clients", label: { fr: "Clients", en: "Customers" } },
          { route: "/ventes/devis", label: { fr: "Devis", en: "Quotes" } },
        ],
      },
    ],
  };
  it("réduit aux écrans implémentés ; sans écran, le module disparaît", () => {
    expect(displayableModules(data, new Set(["/ventes/clients"]))[0]?.items.map((i) => i.route)).toEqual([
      "/ventes/clients",
    ]);
    expect(displayableModules(data, new Set(["/"]))).toEqual([]);
  });
});

describe("registre des écrans", () => {
  it("chaque écran du registre est monté (route réelle) et chemins uniques", () => {
    const paths = SCREENS.map((screen) => screen.path);
    expect(new Set(paths).size).toBe(paths.length);
    for (const path of paths) {
      const matched = matchRoutes(routes, path);
      expect(matched?.some((match) => match.route.path === path), path).toBe(true);
    }
    expect([...IMPLEMENTED_PATHS].sort()).toEqual([...paths].sort());
  });

  it("chaque titre existe en français ET en anglais", () => {
    const read = (tree: unknown, key: string): unknown =>
      key.split(".").reduce<unknown>((node, part) => (node as Record<string, unknown> | undefined)?.[part], tree);
    for (const screen of SCREENS) {
      expect(typeof read(fr, screen.titleKey), screen.titleKey).toBe("string");
      expect(typeof read(en, screen.titleKey), screen.titleKey).toBe("string");
    }
  });
});

describe("pas de sondage périodique", () => {
  it("aucun minuteur répétitif ni rafraîchissement automatique dans le code de l'application", () => {
    const offenders = sourceFiles()
      .filter((file) => !file.path.endsWith("schema.d.ts"))
      // Seul minuteur répétitif autorisé : le compte à rebours AFFICHÉ de « Retry-After » (E2), qui n'appelle jamais le serveur.
      .filter((file) => file.path !== "src/features/auth/session/useCountdown.ts")
      .filter((file) => /setInterval\s*\(|refetchInterval/.test(file.content))
      .map((file) => file.path);
    expect(offenders).toEqual([]);
  });
});

describe("état de la connexion", () => {
  it("notifie seulement les changements", () => {
    const store = createConnectionStore(true);
    const listener = vi.fn();
    const stop = store.subscribe(listener);
    store.set(true);
    expect(listener).not.toHaveBeenCalled();
    store.set(false);
    store.set(false);
    expect(listener).toHaveBeenCalledTimes(1);
    expect(store.get()).toBe(false);
    stop();
    store.set(true);
    expect(listener).toHaveBeenCalledTimes(1);
  });
});

describe("portée des requêtes", () => {
  const ok = () => new Response("{}", { status: 200, headers: { "Content-Type": "application/json" } });

  it("abandonner la portée coupe les requêtes en vol sans appeler la gestion d'expiration", async () => {
    let answer: (response: Response) => void = () => undefined;
    let started = false;
    const onSessionExpired = vi.fn();
    const client = createApiClient({
      baseUrl: "http://serveur.test",
      onSessionExpired,
      fetch: (request) =>
        new Promise<Response>((resolve, reject) => {
          started = true;
          answer = resolve;
          request.signal.addEventListener("abort", () => {
            reject(new DOMException("Aborted", "AbortError"));
          });
        }),
    });
    const pending = client.http.GET("/healthz").catch((error: unknown) => error);
    await vi.waitFor(() => {
      expect(started).toBe(true);
    });
    client.abortInFlight();
    answer(new Response(null, { status: 401 }));
    expect(((await pending) as Error).name).toBe("AbortError");
    expect(onSessionExpired).not.toHaveBeenCalled();
  });

  it("une requête lancée APRÈS l'abandon part normalement", async () => {
    const client = createApiClient({ baseUrl: "http://serveur.test", fetch: () => Promise.resolve(ok()) });
    client.abortInFlight();
    await expect(client.http.GET("/healthz")).resolves.toBeDefined();
  });

  it("le signal fourni par l'appelant reste respecté", async () => {
    const client = createApiClient({
      baseUrl: "http://serveur.test",
      fetch: (request) =>
        new Promise<Response>((_resolve, reject) => {
          const abort = () => {
            reject(new DOMException("Aborted", "AbortError"));
          };
          if (request.signal.aborted) {
            abort();
          }
          request.signal.addEventListener("abort", abort);
        }),
    });
    const controller = new AbortController();
    const pending = client.http.GET("/healthz", { signal: controller.signal }).catch((error: unknown) => error);
    controller.abort();
    expect(((await pending) as Error).name).toBe("AbortError");
  });

  it("une panne réseau marque la connexion perdue ; une annulation ne la marque pas", async () => {
    const client = createApiClient({
      baseUrl: "http://serveur.test",
      fetch: () => Promise.reject(new TypeError("fetch failed")),
    });
    await client.http.GET("/healthz").catch(() => undefined);
    expect(client.connection.get()).toBe(false);

    const quiet = createApiClient({
      baseUrl: "http://serveur.test",
      fetch: () => Promise.reject(new DOMException("Aborted", "AbortError")),
    });
    await quiet.http.GET("/healthz").catch(() => undefined);
    expect(quiet.connection.get()).toBe(true);
  });
});
