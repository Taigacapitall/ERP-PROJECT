// Le jeu de vecteurs est partagé avec le serveur : docs/contrats/neutralisation_formules.json (règle transverse 3).
// Ce fichier ne contient aucune copie des vecteurs.
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

import { describe, expect, it } from "vitest";

import { dateForLanguage } from "@/components/data-table/core/date-input";
import { neutralizeFormula, restoreFormula, serializeTsv, toTsv } from "@/components/data-table/core/tsv";
import type { ColumnDef } from "@/components/data-table/types";

import { random } from "./random";

interface Vector {
  readonly nature: "texte" | "montant" | "date";
  readonly entree: string;
  readonly attendu: string;
}

const FILE = resolve(import.meta.dirname, "../../../docs/contrats/neutralisation_formules.json");
const vectors = JSON.parse(readFileSync(FILE, "utf8")) as readonly Vector[];
const of = (nature: Vector["nature"]) => vectors.filter((vector) => vector.nature === nature);

interface Cell {
  readonly value: string;
}
const textColumn: ColumnDef<Cell> = { id: "v", header: "v", type: "text", accessor: (r) => r.value };
const amountColumn: ColumnDef<Cell> = { id: "v", header: "v", type: "amount", accessor: (r) => r.value };
const dateColumn: ColumnDef<Cell> = { id: "v", header: "v", type: "date", accessor: (r) => r.value };

describe("neutralisation des formules : vecteurs partagés avec le serveur", () => {
  it("le fichier est lisible et couvre les trois natures", () => {
    expect(of("texte").length).toBeGreaterThanOrEqual(17);
    expect(of("montant").length).toBeGreaterThan(0);
    expect(of("date").length).toBeGreaterThan(0);
  });

  it.each(of("texte").map((v) => [JSON.stringify(v.entree), v] as const))(
    "texte %s : neutralizeFormula et toTsv donnent l'attendu",
    (_name, vector) => {
      expect(neutralizeFormula(vector.entree)).toBe(vector.attendu);
      const copied = toTsv([{ value: vector.entree }], [textColumn], "fr");
      expect(copied).toBe(serializeTsv([[vector.attendu]]));
    },
  );

  // Montant : `entree` est le texte copié. Le séparateur décimal est le paramètre du sérialiseur.
  it.each(of("montant").map((v) => [v.entree, v] as const))(
    "montant %s : jamais préfixé",
    (_name, vector) => {
      const separator = vector.entree.includes(",") ? "," : ".";
      const row = { value: vector.entree.replace(",", ".") };
      const copied = toTsv([row], [amountColumn], "en", { decimalSeparator: separator });
      expect(copied).toBe(serializeTsv([[vector.attendu]]));
      expect(copied.startsWith("'")).toBe(false);
    },
  );

  // Date : le serveur écrit l'ISO ; la copie du tableau écrit le format de la langue. Règle commune : jamais préfixée.
  it.each(of("date").map((v) => [v.entree, v] as const))("date %s : jamais préfixée", (_name, vector) => {
    expect(vector.attendu).toBe(vector.entree);
    for (const language of ["fr", "en"] as const) {
      const copied = toTsv([{ value: vector.entree }], [dateColumn], language);
      expect(copied).toBe(serializeTsv([[dateForLanguage(vector.entree, language)]]));
      expect(copied.startsWith("'")).toBe(false);
    }
  });

  it("l'en-tête de colonne suit la même règle", () => {
    const column: ColumnDef<Cell> = { ...textColumn, header: " =cmd" };
    expect(toTsv([], [column], "fr", { headers: true })).toBe("' =cmd\r\n");
  });
});

describe("neutralisation : règle du serveur et aller-retour au collage", () => {
  // Règle du serveur, transcrite telle quelle (documents.py, `neutralize_cell`).
  const server = (value: string) =>
    value !== "" && /^[=+\-@\t\r\n]/.test(value.replace(/^ +/, "")) ? `'${value}` : value;
  const ambiguous = /^' *[=+\-@\t\r\n]/;

  it("donne le même résultat que le serveur sur des textes tirés au hasard (graine 7)", () => {
    const next = random(7);
    const pieces = ["a", "é", " ", "  ", "\t", "\r", "\n", "=", "+", "-", "@", "'", '"', "1", ""];
    for (let i = 0; i < 2000; i += 1) {
      const text = Array.from({ length: next(6) }, () => pieces[next(pieces.length)]).join("");
      expect(neutralizeFormula(text)).toBe(server(text));
      expect(neutralizeFormula(neutralizeFormula(text))).toBe(neutralizeFormula(text));
      if (!ambiguous.test(text)) expect(restoreFormula(neutralizeFormula(text))).toBe(text);
    }
  });

  it.each(["=1", " =1", "\n=1", "-2", "\tx"])("rend %j tel quel après copie puis collage", (text) => {
    expect(restoreFormula(neutralizeFormula(text))).toBe(text);
  });

  // Limite connue et documentée (RAPPORT_E7A_COMPLEMENT, A-03) : la règle étant idempotente, ce texte
  // ressemble à un texte déjà neutralisé.
  it("signale la limite : un texte réel `'=x` n'est pas restitué à l'identique", () => {
    expect(neutralizeFormula("'=x")).toBe("'=x");
    expect(restoreFormula("'=x")).toBe("=x");
  });
});
