// @vitest-environment jsdom
import { describe, expect, it } from "vitest";

import { ApiProblem } from "@/api/problem";
import { createI18n } from "@/i18n";
import { translateError } from "@/i18n/apiErrors";
import { en } from "@/i18n/locales/en";
import { fr } from "@/i18n/locales/fr";

import { sourceFiles } from "./files";

function entries(value: object, prefix = ""): [string, string][] {
  return Object.entries(value).flatMap(([key, child]): [string, string][] =>
    typeof child === "string"
      ? [[`${prefix}${key}`, child]]
      : entries(child as object, `${prefix}${key}.`),
  );
}

const placeholders = (text: string) => [...text.matchAll(/\{\{(\w+)\}\}/g)].map((m) => m[1]).sort();

describe("catalogues FR et EN", () => {
  const french = new Map(entries(fr));
  const english = new Map(entries(en));

  it("ont les mêmes clés, aucune valeur vide, les mêmes variables", () => {
    expect([...english.keys()].sort()).toEqual([...french.keys()].sort());
    for (const [key, value] of french) {
      expect(value.trim(), key).not.toBe("");
      expect(english.get(key)?.trim(), key).not.toBe("");
      expect(placeholders(english.get(key) ?? ""), key).toEqual(placeholders(value));
    }
  });

  it("contiennent toutes les clés écrites dans le code", () => {
    const used = sourceFiles()
      .filter((file) => /\.tsx?$/.test(file.path))
      .flatMap((file) => [...file.content.matchAll(/(?<![\w.])t\("([\w.-]+)"/g)])
      .map((match) => match[1] ?? "");
    expect(used.length).toBeGreaterThan(10);
    expect(used.filter((key) => !french.has(key))).toEqual([]);
  });
});

describe("erreurs de l'API", () => {
  it("traduit un code connu dans les deux langues", () => {
    const error = new ApiProblem(403, "permission_denied", { request_id: "abc" });
    expect(translateError(error, createI18n("fr").t)).toEqual({
      message: fr.errors.codes.permission_denied,
      reference: null,
    });
    expect(translateError(error, createI18n("en").t).message).toBe(
      en.errors.codes.permission_denied,
    );
  });

  it("donne un repli et une référence pour un code inconnu, sans texte technique", () => {
    const error = new ApiProblem(418, "brand_new_code", {
      detail: "Traceback interne",
      request_id: "req-12345678",
    });
    const result = translateError(error, createI18n("fr").t);
    expect(result.message).toBe(fr.errors.unknown);
    expect(result.reference).toContain("req-12345678");
    expect(JSON.stringify(result)).not.toContain("Traceback");
  });

  it("ne prend pas une propriété héritée pour un code", () => {
    const result = translateError(new ApiProblem(400, "toString"), createI18n("fr").t);
    expect(result.message).toBe(fr.errors.unknown);
  });

  it("ne montre jamais le message d'une erreur quelconque", () => {
    const result = translateError(new Error("secret"), createI18n("en").t);
    expect(result).toEqual({ message: en.errors.unknown, reference: null });
  });
});
