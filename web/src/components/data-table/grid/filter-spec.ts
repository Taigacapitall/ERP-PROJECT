// Formulaire du panneau de filtre <-> `FilterSpec` du noyau. Aucune règle propre : les valeurs sont validées par le noyau.
import {
  amountForLanguage,
  parseAmount,
  type ColumnDef,
  type FilterOp,
  type FilterSpec,
  type Result,
  type TableLanguage,
} from "../core";

export interface FilterForm {
  readonly op: FilterOp;
  readonly first: string;
  readonly second: string;
  readonly list: readonly string[];
}

export const needsValue = (op: FilterOp) => op !== "empty" && op !== "notempty";

const invalid: Result<never> = { ok: false, code: "invalid_filter_value" };

function inputText<Row>(column: ColumnDef<Row>, canonical: string, language: TableLanguage): string {
  return column.type === "amount" ? amountForLanguage(canonical, language) : canonical;
}

export function formFromSpec<Row>(
  column: ColumnDef<Row>,
  spec: FilterSpec | undefined,
  ops: readonly FilterOp[],
  language: TableLanguage,
): FilterForm {
  const firstOption = column.type === "enum" ? (column.options?.[0]?.value ?? "") : "";
  if (spec === undefined) return { op: ops[0] ?? "eq", first: firstOption, second: "", list: [] };
  const { op, value } = spec;
  if (value === null) return { op, first: firstOption, second: "", list: [] };
  if (typeof value === "string") return { op, first: inputText(column, value, language), second: "", list: [] };
  const texts = value.map((item) => inputText(column, item, language));
  return { op, first: texts[0] ?? firstOption, second: texts[1] ?? "", list: value };
}

export function specFromForm<Row>(
  column: ColumnDef<Row>,
  form: FilterForm,
  language: TableLanguage,
): Result<FilterSpec> {
  const { op } = form;
  const columnId = column.id;
  const parse = (text: string): Result<string> => {
    if (column.type === "amount") return parseAmount(text, { language, currency: null });
    return text === "" ? invalid : { ok: true, value: text };
  };
  if (!needsValue(op)) return { ok: true, value: { columnId, op, value: null } };
  if (op === "in") {
    return form.list.length === 0 ? invalid : { ok: true, value: { columnId, op, value: form.list } };
  }
  if (op === "between") {
    const from = parse(form.first);
    if (!from.ok) return from;
    const to = parse(form.second);
    return to.ok ? { ok: true, value: { columnId, op, value: [from.value, to.value] } } : to;
  }
  const single = parse(form.first);
  return single.ok ? { ok: true, value: { columnId, op, value: single.value } } : single;
}
