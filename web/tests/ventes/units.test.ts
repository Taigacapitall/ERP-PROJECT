import { describe, expect, it } from "vitest";

import { ApiProblem } from "@/api/problem";
import { ventesErrorKey } from "@/features/ventes/errors";
import { newId, newIdempotencyKey } from "@/features/ventes/ids";
import { ventesKey } from "@/features/ventes/keys";
import { isZeroAmount } from "@/features/ventes/money";
import { DISPLAY_STATES, invoiceStatePill, stateStyle, type PillState } from "@/features/ventes/status";
import { en } from "@/i18n/locales/en";
import { fr } from "@/i18n/locales/fr";
import { frVentesErrors } from "@/i18n/locales/ventes.fr";

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;

describe("états", () => {
  it.each([...DISPLAY_STATES, "active", "inactive"] as PillState[])("%s a un libellé FR et EN", (state) => {
    expect(stateStyle(state).labelKey).toBe(`ventes.state.${state}`);
    expect(fr.ventes.state[state]).toBeTruthy();
    expect(en.ventes.state[state]).toBeTruthy();
  });

  it("applique la charte et ne devine rien", () => {
    expect(invoiceStatePill("paid")?.variant).toBe("solid");
    expect(invoiceStatePill("issued")?.variant).toBe("outline");
    expect(invoiceStatePill("overdue")).toMatchObject({ variant: "alert", icon: "alert" });
    expect(invoiceStatePill("draft")?.variant).toBe("dashed");
    expect(invoiceStatePill("unknown")).toBeNull();
  });
});

describe("erreurs, identifiants, clés, montants", () => {
  it("donne une clé existante pour chaque code connu", () => {
    for (const code of Object.keys(frVentesErrors)) {
      expect(ventesErrorKey(new ApiProblem(400, code))?.key).toBe(`errors.codes.${code}`);
      expect(Object.hasOwn(fr.errors.codes, code)).toBe(true);
      expect(Object.hasOwn(en.errors.codes, code)).toBe(true);
    }
    expect(ventesErrorKey(new ApiProblem(400, "brand_new"))).toBeNull();
    expect(ventesErrorKey(new Error("x"))).toBeNull();
  });

  it("génère des UUID v4 distincts, avec ou sans randomUUID", () => {
    expect(newId()).toMatch(UUID);
    expect(newIdempotencyKey()).not.toBe(newIdempotencyKey());
    const real = globalThis.crypto;
    Object.defineProperty(globalThis, "crypto", {
      configurable: true,
      value: { getRandomValues: real.getRandomValues.bind(real) },
    });
    try {
      expect(newId()).toMatch(UUID);
    } finally {
      Object.defineProperty(globalThis, "crypto", { configurable: true, value: real });
    }
  });

  it("préfixe les clés et reconnaît un zéro", () => {
    expect(ventesKey("c1", "a", 2)).toEqual(["ventes", "c1", "a", 2]);
    expect(["0", "0.00", "-0.0"].every(isZeroAmount)).toBe(true);
    expect(["0.01", "10", ""].some(isZeroAmount)).toBe(false);
  });
});
