// Filtres locaux. Les valeurs du modèle sont canoniques (décimal, date ISO, valeur d'option) :
// il reste le même quelle que soit la langue. Une cellule vide ou illisible ne satisfait que
// `empty` (si vide), `notempty` (si illisible) et `ne` (comme Excel).
import type {
  ColumnDef,
  ColumnType,
  FilterOp,
  FilterSpec,
  Result,
  TableLanguage,
} from "../types";

import { cellValue } from "./cells";
import { isIsoDate } from "./date-input";
import { compareDecimals, parseDecimal } from "./decimal";
import { fail, ok } from "./result";
import { containsText, sameText, startsWithText } from "./text";

const COMMON: readonly FilterOp[] = ["eq", "ne", "in", "empty", "notempty"];
const RANGE: readonly FilterOp[] = [...COMMON, "gt", "gte", "lt", "lte", "between"];
const OPERATORS: Readonly<Record<ColumnType, readonly FilterOp[]>> = {
  text: [...COMMON, "contains", "startswith"],
  amount: RANGE,
  date: RANGE,
  enum: COMMON,
};

type Predicate<Row> = (row: Row) => boolean;

function operands({ op, value }: FilterSpec): readonly string[] | null {
  if (op === "empty" || op === "notempty") return value === null ? [] : null;
  const list = typeof value === "string" ? [value] : value;
  if (list === null || list.length === 0 || list.includes("")) return null;
  if (op === "between") return typeof value !== "string" && list.length === 2 ? list : null;
  if (op === "in") return typeof value !== "string" ? list : null;
  return typeof value === "string" ? list : null;
}

/** -1, 0 ou 1 entre une cellule et un opérande, selon le type de la colonne. */
function order(type: "amount" | "date", cell: string, operand: string): number {
  if (type === "date") return cell === operand ? 0 : cell < operand ? -1 : 1;
  const left = parseDecimal(cell);
  const right = parseDecimal(operand);
  return left.ok && right.ok ? compareDecimals(left.value, right.value) : Number.NaN;
}

function matches(
  type: ColumnType,
  op: FilterOp,
  cell: string,
  values: readonly string[],
  language: TableLanguage,
): boolean {
  const [first = "", second = ""] = values;
  if (type === "text") {
    if (op === "contains") return containsText(cell, first, language);
    if (op === "startswith") return startsWithText(cell, first, language);
  }
  const equals = (operand: string) => {
    if (type === "text") return sameText(cell, operand, language);
    if (type === "enum") return cell === operand;
    return order(type, cell, operand) === 0;
  };
  if (op === "eq" || op === "in") return values.some(equals);
  if (op === "ne") return !equals(first);
  if (type !== "amount" && type !== "date") return false;
  const result = order(type, cell, first);
  if (op === "gt") return result > 0;
  if (op === "gte") return result >= 0;
  if (op === "lt") return result < 0;
  if (op === "lte") return result <= 0;
  return result >= 0 && order(type, cell, second) <= 0;
}

function predicate<Row>(
  columns: readonly ColumnDef<Row>[],
  filter: FilterSpec,
  language: TableLanguage,
): Result<Predicate<Row>> {
  const column = columns.find((candidate) => candidate.id === filter.columnId);
  if (column === undefined) return fail("unknown_column");
  const { type } = column;
  const { op } = filter;
  if (!OPERATORS[type].includes(op)) return fail("operator_not_allowed");
  const values = operands(filter);
  const valid =
    values !== null &&
    (type !== "amount" || values.every((value) => parseDecimal(value).ok)) &&
    (type !== "date" || values.every(isIsoDate));
  if (!valid) return fail("invalid_filter_value");
  return ok((row) => {
    const cell = cellValue(column, row);
    if (op === "empty") return cell.kind === "empty";
    if (op === "notempty") return cell.kind !== "empty";
    if (cell.kind === "empty" || cell.kind === "invalid") return op === "ne";
    return matches(type, op, cell.value, values, language);
  });
}

/** Tous les filtres sont validés avant d'être appliqués, puis combinés par « et ». */
export function filterRows<Row>(
  rows: readonly Row[],
  columns: readonly ColumnDef<Row>[],
  filters: readonly FilterSpec[],
  language: TableLanguage,
): Result<Row[]> {
  const predicates: Predicate<Row>[] = [];
  for (const filter of filters) {
    const built = predicate(columns, filter, language);
    if (!built.ok) return built;
    predicates.push(built.value);
  }
  return ok(rows.filter((row) => predicates.every((test) => test(row))));
}
