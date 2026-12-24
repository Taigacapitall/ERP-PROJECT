// Feuille de lignes d'un brouillon : objet immuable, sans React. Les valeurs restent le TEXTE saisi.
import { planEdits } from "@/components/data-table/edit/paste";

export const MAX_LINES = 200;

/** Colonnes collables depuis un tableur, dans l'ordre attendu. */
export const PASTE_COLUMNS = ["designation", "quantity", "unitPrice", "discount"] as const;
export type PasteColumn = (typeof PASTE_COLUMNS)[number];
export type LineField = PasteColumn | "taxGroup" | "itemCode";

export type Line = Readonly<Record<LineField, string>> & { readonly key: number };

export type PasteResult =
  | { readonly ok: true; readonly sheet: LineSheet }
  | { readonly ok: false; readonly reason: "too_many_lines" | "unreadable" };

const slot = (line: Line) => String(line.key);

const blank = (key: number): Line => ({
  key,
  designation: "",
  quantity: "1",
  unitPrice: "",
  discount: "",
  taxGroup: "",
  itemCode: "",
});

export class LineSheet {
  private constructor(
    readonly lines: readonly Line[],
    private readonly nextKey: number,
  ) {}

  static initial(): LineSheet {
    return new LineSheet([blank(1)], 2);
  }

  /** Ligne laissée telle qu'elle a été créée : ignorée à l'enregistrement. */
  static isBlank(line: Line): boolean {
    return (
      line.designation.trim() === "" &&
      line.unitPrice.trim() === "" &&
      line.discount.trim() === "" &&
      line.itemCode.trim() === "" &&
      (line.quantity.trim() === "" || line.quantity.trim() === "1")
    );
  }

  get full(): boolean {
    return this.lines.length >= MAX_LINES;
  }

  get untouched(): boolean {
    return this.lines.every((line) => LineSheet.isBlank(line));
  }

  add(): LineSheet {
    return this.full ? this : new LineSheet([...this.lines, blank(this.nextKey)], this.nextKey + 1);
  }

  /** La dernière ligne n'est jamais supprimée : elle est remise à vide. */
  remove(key: number): LineSheet {
    const rest = this.lines.filter((line) => line.key !== key);
    return rest.length > 0 ? new LineSheet(rest, this.nextKey) : new LineSheet([blank(this.nextKey)], this.nextKey + 1);
  }

  set(key: number, field: LineField, value: string): LineSheet {
    return new LineSheet(
      this.lines.map((line) => (line.key === key ? { ...line, [field]: value } : line)),
      this.nextKey,
    );
  }

  /** Colle un bloc de tableur à partir d'une cellule (analyse : celle de la grille E7c). Tout ou rien. */
  paste(row: number, column: PasteColumn, text: string, language: "fr" | "en"): PasteResult {
    // Des lignes vides jusqu'à la limite : le plan peut s'étendre, jamais au-delà.
    const room = Array.from({ length: MAX_LINES - this.lines.length }, (_, index) => blank(this.nextKey + index));
    const rows = [...this.lines, ...room];
    const plan = planEdits<Line>(text, {
      rows,
      language,
      getRowId: slot,
      anchor: { row, column: PASTE_COLUMNS.indexOf(column) },
      columns: PASTE_COLUMNS.map((field) => ({
        id: field,
        header: field,
        type: "text" as const,
        editable: true,
        clearable: true,
        accessor: (line: Line) => line[field],
      })),
    });
    if (!plan.ok) {
      const overflow = plan.issues.some((issue) => issue.row >= MAX_LINES);
      return { ok: false, reason: overflow ? "too_many_lines" : "unreadable" };
    }
    const changes = new Map(plan.plan.changes.map((change) => [change.rowId, change.values]));
    const last = rows.reduce((end, line, index) => (changes.has(slot(line)) ? index + 1 : end), this.lines.length);
    const lines = rows.slice(0, last).map((line) => {
      let next = line;
      for (const field of PASTE_COLUMNS) {
        const values = changes.get(slot(line));
        if (values === undefined || !(field in values)) continue;
        const cell = values[field] ?? "";
        const value = field === "discount" ? cell.replace(/\s*%\s*$/, "") : cell;
        next = { ...next, [field]: value.trim() };
      }
      return next;
    });
    return { ok: true, sheet: new LineSheet(lines, this.nextKey + Math.max(last - this.lines.length, 0)) };
  }
}

/** Vrai pour un bloc venant d'un tableur ; un texte simple suit le collage normal du champ. */
export function isBlock(text: string): boolean {
  return /[\t\n\r]/.test(text.replace(/\r?\n$/, ""));
}
