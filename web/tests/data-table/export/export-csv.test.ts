import { readFileSync } from "node:fs";
import { resolve } from "node:path";

import { describe, expect, it } from "vitest";

import { buildCsv, csvCell, CSV_BOM } from "@/components/data-table/export/csv";
import { isoToday, MAX_FILE_NAME_LENGTH, safeFileName } from "@/components/data-table/export/filename";
import type { ColumnDef } from "@/components/data-table/core";

import { COLUMNS, CUSTOMERS, type Customer } from "../edit/fixtures";
import { must } from "../must";

interface Vector {
  readonly nature: "texte" | "montant" | "date";
  readonly entree: string;
  readonly attendu: string;
}
// Jeu de vecteurs partagé avec le serveur : lu, jamais copié (règle transverse 3).
const FILE = resolve(import.meta.dirname, "../../../../docs/contrats/neutralisation_formules.json");
const vectors = JSON.parse(readFileSync(FILE, "utf8")) as readonly Vector[];
const of = (nature: Vector["nature"]) => vectors.filter((vector) => vector.nature === nature);

interface Cell {
  readonly value: string;
}
const text: ColumnDef<Cell> = { id: "v", header: "v", type: "text", accessor: (r) => r.value };
const amount: ColumnDef<Cell> = { id: "v", header: "v", type: "amount", accessor: (r) => r.value };
const date: ColumnDef<Cell> = { id: "v", header: "v", type: "date", accessor: (r) => r.value };

describe("9. export CSV client : vecteurs partagés avec neutralize_cell", () => {
  it.each(of("texte").map((v) => [JSON.stringify(v.entree), v] as const))("texte %s", (_name, vector) => {
    expect(csvCell(text, { value: vector.entree }, { language: "fr" })).toBe(vector.attendu);
  });

  it.each(of("montant").map((v) => [v.entree, v] as const))("montant %s : jamais préfixé, séparateur = paramètre de la copie", (_name, vector) => {
    const separator = vector.entree.includes(",") ? "," : ".";
    const cell = csvCell(amount, { value: vector.entree.replace(",", ".") }, { language: "en", decimalSeparator: separator });
    expect(cell).toBe(vector.attendu);
    expect(cell.startsWith("'")).toBe(false);
  });

  it.each(of("date").map((v) => [v.entree, v] as const))("date %s : ISO, jamais préfixée, quelle que soit la langue", (_name, vector) => {
    for (const language of ["fr", "en"] as const) expect(csvCell(date, { value: vector.entree }, { language })).toBe(vector.attendu);
  });

  it("un montant négatif typé n'est pas préfixé alors que le même texte l'est", () => {
    expect(csvCell(amount, { value: "-5.00" }, { language: "fr" })).toBe("-5,00");
    expect(csvCell(text, { value: "-2+3" }, { language: "fr" })).toBe("'-2+3");
    expect(csvCell(text, { value: " =1" }, { language: "fr" })).toBe("' =1");
  });

  it("l'en-tête suit la même règle", () => {
    expect(buildCsv([], [{ ...text, header: "=cmd" }], { language: "fr" })).toBe(`${CSV_BOM}'=cmd\r\n`);
  });
});

describe("9. export CSV client : contenu exact", () => {
  const cols = (...ids: string[]): readonly ColumnDef<Customer>[] => ids.map((id) => COLUMNS.find((column) => column.id === id)).filter((column): column is NonNullable<typeof column> => column !== undefined);

  it("BOM, `;`, CRLF, en-têtes traduits, dates ISO, montants au format de la langue", () => {
    const csv = buildCsv(CUSTOMERS.slice(0, 2), cols("code", "limit", "since", "status"), { language: "fr" });
    expect(csv).toBe(`${CSV_BOM}Code;Plafond;Depuis;Statut\r\nCL-001;1240,00;2026-03-10;Actif\r\nCL-002;500,50;2026-01-05;Actif\r\n`);
    expect(csv.charCodeAt(0)).toBe(0xfeff);
    expect(csv.endsWith("\r\n")).toBe(true);
    expect(csv.replaceAll("\r\n", "").includes("\n")).toBe(false);
  });

  it("anglais : point décimal ; le séparateur est le MÊME paramètre que la copie", () => {
    expect(buildCsv(CUSTOMERS.slice(0, 1), cols("limit"), { language: "en" })).toBe(`${CSV_BOM}Plafond\r\n1240.00\r\n`);
    expect(buildCsv(CUSTOMERS.slice(0, 1), cols("limit"), { language: "en", decimalSeparator: "," })).toBe(`${CSV_BOM}Plafond\r\n1240,00\r\n`);
    expect(buildCsv(CUSTOMERS.slice(0, 1), cols("limit"), { language: "fr", decimalSeparator: "." })).toBe(`${CSV_BOM}Plafond\r\n1240.00\r\n`);
  });

  it("colonnes affichées seulement, dans l'ordre donné", () => {
    const csv = buildCsv(CUSTOMERS.slice(0, 1), cols("since", "code"), { language: "fr" });
    expect(csv).toBe(`${CSV_BOM}Depuis;Code\r\n2026-03-10;CL-001\r\n`);
    expect(csv).not.toMatch(/Nom|Société/);
  });

  it("accents conservés ; guillemets, point-virgule, tabulation et saut de ligne protégés", () => {
    const rows: Customer[] = [
      { ...must(CUSTOMERS[0]), name: 'Chez "Paul"; SARL' },
      { ...must(CUSTOMERS[1]), name: "Étoile\ndu Sud" },
      { ...must(CUSTOMERS[2]), name: "a\tb" },
    ];
    const csv = buildCsv(rows, cols("name"), { language: "fr" });
    expect(csv).toBe(`${CSV_BOM}Nom\r\n"Chez ""Paul""; SARL"\r\n"Étoile\ndu Sud"\r\na\tb\r\n`);
    expect(buildCsv(CUSTOMERS.slice(0, 1), cols("name"), { language: "fr" })).toContain("Société Kasaï Négo");
  });

  it("valeur vide et valeur illisible : vide, ou rendue telle quelle (neutralisée si besoin)", () => {
    const rows: Customer[] = [{ ...must(CUSTOMERS[0]), city: null, limit: "pas un nombre", since: "=2026" }];
    expect(buildCsv(rows, cols("city", "limit", "since"), { language: "fr" })).toBe(`${CSV_BOM}Ville;Plafond;Depuis\r\n;pas un nombre;'=2026\r\n`);
  });

  it("zéro ligne : BOM et en-têtes seulement", () => {
    expect(buildCsv([], cols("code", "name"), { language: "fr" })).toBe(`${CSV_BOM}Code;Nom\r\n`);
  });

  it("10 000 lignes en moins de deux secondes", () => {
    const rows = Array.from({ length: 10_000 }, (_, n) => ({ ...must(CUSTOMERS[0]), id: `c${String(n)}`, name: `Client ${String(n)}` }));
    const start = performance.now();
    const csv = buildCsv(rows, cols("code", "name", "limit", "since"), { language: "fr" });
    expect(performance.now() - start).toBeLessThan(2000);
    expect(csv.split("\r\n")).toHaveLength(10_002);
  });
});

describe("10. nom de fichier sûr", () => {
  it.each([
    ["../../etc/passwd", "etc passwd.csv"],
    ["a\\b:c*d?e\"f<g>h|i", "a b c d e f g h i.csv"],
    ["rapport.csv", "rapport.csv"],
    ["RAPPORT.CSV", "RAPPORT.csv"],
    ["  ..  ", "export.csv"],
    ["", "export.csv"],
    ["CON", "export.csv"],
    ["com1", "export.csv"],
    ["nul.", "export.csv"],
    ["ligne\u0000\u202eexe", "ligne exe.csv"],
    ["factures 2026-12-19", "factures 2026-12-19.csv"],
  ])("%j -> %j", (input, expected) => {
    expect(safeFileName(input, "csv", "export")).toBe(expected);
  });

  it("borne la longueur sans casser un caractère composé", () => {
    const name = safeFileName("é".repeat(500), "csv", "export");
    expect(Array.from(name.replace(".csv", ""))).toHaveLength(MAX_FILE_NAME_LENGTH);
    expect(safeFileName("😀".repeat(500), "xlsx", "export").endsWith(".xlsx")).toBe(true);
  });

  it("isoToday donne aaaa-mm-jj sur la date locale", () => {
    expect(isoToday(new Date(2026, 11, 9))).toBe("2026-12-09");
  });
});
