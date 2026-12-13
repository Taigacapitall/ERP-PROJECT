import { describe, expect, it, vi } from "vitest";

import { parseRetryAfter } from "@/api/problem";
import { getDeviceId } from "@/features/auth/session/device";
import {
  destinationAfterSignIn,
  loginLocation,
  safeRedirect,
} from "@/features/auth/session/safe-redirect";
import { resolveGate } from "@/features/auth/session/state";
import { formatCountdown } from "@/features/auth/session/useCountdown";

import { me } from "./fake-api";

describe("safeRedirect : seuls les chemins internes passent", () => {
  it.each([
    ["/", "/"],
    ["/clients", "/clients"],
    ["/ventes/factures?statut=emise&page=2", "/ventes/factures?statut=emise&page=2"],
    ["/ventes#haut", "/ventes#haut"],
    ["/accents/é", "/accents/é"],
  ])("accepte %s", (input, expected) => {
    expect(safeRedirect(input)).toBe(expected);
  });

  it.each([
    ["absent", null],
    ["vide", ""],
    ["hôte externe", "https://evil.test/"],
    ["schéma relatif", "//evil.test/x"],
    ["schéma relatif avec antislash", "/\\evil.test"],
    ["antislash", "\\\\evil.test"],
    ["sans barre", "clients"],
    ["javascript", "javascript:alert(1)"],
    ["data", "data:text/html,<script>1</script>"],
    ["tabulation dans le schéma", "/\t/evil.test"],
    ["retour à la ligne", "/\n/evil.test"],
    ["caractère de contrôle", "/\u0000x"],
    ["barre encodée", "/%2fevil.test"],
    ["antislash encodé", "/%5cevil.test"],
    ["retour à la ligne encodé", "/%0a/evil.test"],
    ["http", "http://evil.test"],
    ["espace initial", " /clients"],
  ])("refuse %s", (_name, input) => {
    expect(safeRedirect(input)).toBe("/");
  });
});

describe("adresses de connexion", () => {
  it("retient la page demandée, pas l'accueil ni les écrans d'étape", () => {
    expect(loginLocation("/clients?x=1")).toBe("/connexion?suite=%2Fclients%3Fx%3D1");
    for (const step of ["/", "/mot-de-passe", "/entreprise", "/connexion", "/entreprise?suite=%2Fx"]) {
      expect(loginLocation(step)).toBe("/connexion");
    }
    expect(loginLocation("//evil.test")).toBe("/connexion");
  });

  it("envoie vers l'étape imposée en gardant la suite", () => {
    expect(destinationAfterSignIn(null, "/clients")).toBe("/clients");
    expect(destinationAfterSignIn(null, "//evil.test")).toBe("/");
    expect(destinationAfterSignIn({ to: "/entreprise" }, "/clients")).toBe(
      "/entreprise?suite=%2Fclients",
    );
    expect(destinationAfterSignIn({ to: "/entreprise" }, null)).toBe("/entreprise");
    expect(destinationAfterSignIn({ to: "/mot-de-passe" }, "/clients")).toBe("/mot-de-passe");
  });
});

describe("garde de route (indicateurs du serveur)", () => {
  it("mot de passe temporaire : tout mène au changement de mot de passe", () => {
    const temporary = me({ must_change_password: true });
    expect(resolveGate(temporary, "app")).toEqual({ kind: "redirect", to: "/mot-de-passe" });
    expect(resolveGate(temporary, "company")).toEqual({ kind: "redirect", to: "/mot-de-passe" });
    expect(resolveGate(temporary, "password")).toEqual({ kind: "allow" });
  });

  it("sans entreprise active : choix de l'entreprise d'abord", () => {
    const choosing = me({ entreprise: null });
    expect(resolveGate(choosing, "app")).toEqual({ kind: "redirect", to: "/entreprise" });
    expect(resolveGate(choosing, "company")).toEqual({ kind: "allow" });
  });

  it("2FA exigée et absente : écran bloquant partout sauf mot de passe et entreprise", () => {
    const blocked = me({ must_enroll_2fa: true });
    expect(resolveGate(blocked, "app")).toEqual({ kind: "enroll" });
    expect(resolveGate(blocked, "company")).toEqual({ kind: "allow" });
  });

  it("session complète : accès", () => {
    expect(resolveGate(me(), "app")).toEqual({ kind: "allow" });
  });
});

describe("petits utilitaires", () => {
  it("lit Retry-After en secondes entières seulement", () => {
    expect(parseRetryAfter("42")).toBe(42);
    for (const bad of [null, "", "0", "-1", "1.5", "abc", "Wed, 21 Oct 2026 07:28:00 GMT", "99999999"]) {
      expect(parseRetryAfter(bad), String(bad)).toBeNull();
    }
  });

  it("formate le compte à rebours avec les chiffres de la langue", () => {
    expect(formatCountdown(65, "fr")).toBe("1:05");
    expect(formatCountdown(9, "en")).toBe("0:09");
    expect(formatCountdown(3600, "en")).toBe("60:00");
  });
});

describe("identifiant d'appareil", () => {
  // @vitest-environment jsdom est global à ce fichier via le stockage simulé ci-dessous.
  it("est stable, valide pour le serveur et survit à un stockage cassé", () => {
    const store = new Map<string, string>();
    vi.stubGlobal("window", {
      localStorage: {
        getItem: (key: string) => store.get(key) ?? null,
        setItem: (key: string, value: string) => store.set(key, value),
      },
    });
    const first = getDeviceId();
    expect(first).toMatch(/^[A-Za-z0-9_-]{8,64}$/);
    expect(getDeviceId()).toBe(first);
    store.set("vorpal.device", "valeur invalide!");
    expect(getDeviceId()).not.toBe("valeur invalide!");

    vi.stubGlobal("window", {
      localStorage: {
        getItem: () => {
          throw new Error("interdit");
        },
        setItem: () => {
          throw new Error("interdit");
        },
      },
    });
    expect(getDeviceId()).toMatch(/^[A-Za-z0-9_-]{8,64}$/);
  });
});
