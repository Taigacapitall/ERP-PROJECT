// TSV façon Excel : copie, analyse et plan de collage. Rien n'est modifié ici.
import type {
  CellValue,
  ColumnDef,
  DecimalSeparator,
  PasteCell,
  PasteOptions,
  PastePlan,
  Result,
  TableLanguage,
  TsvLimits,
} from "../types";

import { parseAmount } from "./amount-input";
import { cellCurrency, cellText, cellValue } from "./cells";
import { parseDate } from "./date-input";
import { fail, ok } from "./result";
import { sameText } from "./text";

/** Plafonds de collage (E7a-6) : un seul endroit pour les changer. */
export const MAX_PASTE_CELLS = 100_000;
export const MAX_PASTE_BYTES = 5 * 1024 * 1024;
export const PASTE_LIMITS: TsvLimits = { maxCells: MAX_PASTE_CELLS, maxBytes: MAX_PASTE_BYTES };

const NEEDS_QUOTES = /[\t\r\n"]/;
// Règle unique, alignée sur `neutralize_cell` (vorpal/modules/ventes/services/documents.py) et prouvée par
// `docs/contrats/neutralisation_formules.json` : après les espaces de tête (`lstrip(" ")`), un début par
// `= + - @ \t \r \n` reçoit une apostrophe. Une apostrophe n'en est pas un : la règle est idempotente.
const FORMULA = /^ *[=+\-@\t\r\n]/;
const NEUTRALIZED = /^' *[=+\-@\t\r\n]/;

/** Empêche un tableur d'exécuter un texte comme une formule. Même résultat que le serveur. */
export function neutralizeFormula(text: string): string {
  return FORMULA.test(text) ? `'${text}` : text;
}

/**
 * Inverse de `neutralizeFormula` au collage. Limite connue : la règle étant idempotente, un texte réel
 * qui commence par `'=` (ou `'` + espaces + déclencheur) est indiscernable d'un texte neutralisé.
 */
export function restoreFormula(text: string): string {
  return NEUTRALIZED.test(text) ? text.slice(1) : text;
}

const quote = (field: string) =>
  NEEDS_QUOTES.test(field) ? `"${field.replaceAll('"', '""')}"` : field;

/** Chaque ligne, dernière comprise, se termine par CRLF : une dernière ligne vide n'est pas perdue. */
export function serializeTsv(matrix: readonly (readonly string[])[]): string {
  return matrix.map((row) => `${row.map(quote).join("\t")}\r\n`).join("");
}

/** Copie de lignes affichées. Les montants et les dates typés ne sont pas préfixés. */
export function toTsv<Row>(
  rows: readonly Row[],
  columns: readonly ColumnDef<Row>[],
  language: TableLanguage,
  options: { readonly headers?: boolean; readonly decimalSeparator?: DecimalSeparator } = {},
): string {
  const body = rows.map((row) =>
    columns.map((column) => {
      const text = cellText(column, row, language, options.decimalSeparator);
      // Un montant ou une date lisibles ne sont pas des formules (`-5,00`).
      const { kind } = cellValue(column, row);
      return kind === "amount" || kind === "date" ? text : neutralizeFormula(text);
    }),
  );
  const head = options.headers === true ? [columns.map((c) => neutralizeFormula(c.header))] : [];
  return serializeTsv([...head, ...body]);
}

/** Taille UTF-8, arrêtée dès que le plafond est dépassé. */
function exceedsBytes(text: string, maxBytes: number): boolean {
  if (text.length > maxBytes) return true;
  let bytes = 0;
  for (const character of text) {
    const code = character.codePointAt(0) ?? 0;
    bytes += code < 0x80 ? 1 : code < 0x800 ? 2 : code < 0x10000 ? 3 : 4;
    if (bytes > maxBytes) return true;
  }
  return false;
}

interface Field {
  readonly value: string;
  readonly end: number;
}

const isDelimiter = (character: string) =>
  character === "" || character === "\t" || character === "\r" || character === "\n";

/** Champ entre guillemets ; `null` s'il faut le lire tel quel (`"Chez Paul" SARL`). */
function quotedField(text: string, start: number): Result<Field | null> {
  let value = "";
  let from = start + 1;
  for (;;) {
    const close = text.indexOf('"', from);
    if (close === -1) return fail("unterminated_quote");
    value += text.slice(from, close);
    if (text.charAt(close + 1) !== '"') {
      return ok(isDelimiter(text.charAt(close + 1)) ? { value, end: close + 1 } : null);
    }
    value += '"';
    from = close + 2;
  }
}

function plainField(text: string, start: number): Field {
  let end = start;
  while (!isDelimiter(text.charAt(end))) end += 1;
  return { value: text.slice(start, end), end };
}

export function parseTsv(text: string, limits: TsvLimits = PASTE_LIMITS): Result<string[][]> {
  if (exceedsBytes(text, limits.maxBytes)) return fail("paste_too_large");
  const rows: string[][] = [];
  let row: string[] = [];
  let cells = 0;
  let position = 0;
  while (position < text.length || row.length > 0) {
    let field: Field | null = null;
    if (text.charAt(position) === '"') {
      const quoted = quotedField(text, position);
      if (!quoted.ok) return quoted;
      field = quoted.value;
    }
    field ??= plainField(text, position);
    row.push(field.value);
    cells += 1;
    if (cells > limits.maxCells) return fail("paste_too_large");
    position = field.end;
    if (text.charAt(position) === "\t") {
      position += 1;
    } else {
      position += text.startsWith("\r\n", position) ? 2 : 1;
      rows.push(row);
      row = [];
    }
  }
  return ok(rows);
}

function enumValue<Row>(
  column: ColumnDef<Row>,
  input: string,
  language: TableLanguage,
): Result<CellValue> {
  const text = restoreFormula(input);
  const options = column.options ?? [];
  const exact = options.filter((option) => option.value === text || option.label === text);
  const found =
    exact.length > 0 ? exact : options.filter((o) => sameText(o.label, text, language));
  const [first, second] = found;
  if (first === undefined || second !== undefined) return fail("unknown_option");
  return ok({ kind: "enum", value: first.value });
}

function pastedValue<Row>(
  column: ColumnDef<Row>,
  row: Row,
  input: string,
  language: TableLanguage,
): Result<CellValue> {
  if (column.editable !== true) return fail("read_only_cell");
  if (input === "") return ok({ kind: "empty" });
  switch (column.type) {
    case "text":
      return ok({ kind: "text", value: restoreFormula(input) });
    case "enum":
      return enumValue(column, input, language);
    case "date": {
      const day = parseDate(input, language);
      return day.ok ? ok({ kind: "date", value: day.value }) : day;
    }
    case "amount": {
      const currency = cellCurrency(column, row);
      if (column.currency !== undefined && currency === null) return fail("missing_currency");
      const amount = parseAmount(input, { language, currency });
      return amount.ok ? ok({ kind: "amount", value: amount.value, currency }) : amount;
    }
  }
}

/** Résultat prévu pour chaque cellule collée à partir de l'ancre. N'applique rien. */
export function planPaste<Row>(text: string, options: PasteOptions<Row>): Result<PastePlan> {
  const { rows, columns, language, anchor, limits } = options;
  const parsed = parseTsv(text, limits);
  if (!parsed.ok) return parsed;
  const cells = parsed.value.flatMap((fields, i) =>
    fields.map((input, j): PasteCell => {
      const position = { row: anchor.row + i, column: anchor.column + j };
      const row = rows[position.row];
      const column = columns[position.column];
      const result =
        row === undefined || column === undefined
          ? fail("out_of_bounds")
          : pastedValue(column, row, input, language);
      return { ...position, columnId: column?.id ?? null, input, result };
    }),
  );
  return ok({ cells });
}
