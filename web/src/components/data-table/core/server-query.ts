// Tri et filtres -> paramètres D3. Refuse avant l'envoi ce que `vorpal/plateforme/api/filters.py`
// (et `pagination.py` pour les dates) refuserait avec un 422.
import type { FilterSpec, Result, ServerField, SortSpec } from "../types";

import { isIsoDate } from "./date-input";
import { fail, ok } from "./result";

export const MAX_SORT_TERMS = 3;
export const MAX_FILTERS = 10;
export const MAX_IN_VALUES = 50;
export const MAX_PARAM_LENGTH = 500;
const MAX_SCALAR_LENGTH = 200;
const FIELD_NAME = /^[a-z_]{1,40}$/;
const DATETIME =
  /^(\d{4}-\d{2}-\d{2})T(?:[01]\d|2[0-3]):[0-5]\d(?::[0-5]\d(?:\.\d{1,6})?)?(?:Z|[+-](?:[01]\d|2[0-3]):[0-5]\d)$/;

export type QueryParams = readonly (readonly [string, string])[];

/** Longueur en points de code, comme `len()` en Python. */
const length = (text: string) => Array.from(text).length;

const findField = (fields: readonly ServerField[], name: string) =>
  FIELD_NAME.test(name) ? fields.find((field) => field.name === name) : undefined;

function checkScalar(field: ServerField, value: string): Result<string> {
  switch (field.kind) {
    case "id":
    case "string":
      if (value === "") return fail("invalid_filter_value");
      return length(value) > MAX_SCALAR_LENGTH ? fail("value_too_long") : ok(value);
    case "enum":
      return field.choices?.includes(value) === true ? ok(value) : fail("invalid_filter_value");
    case "bool":
      return value === "true" || value === "false" ? ok(value) : fail("invalid_filter_value");
    case "date":
      return isIsoDate(value) ? ok(value) : fail("invalid_filter_value");
    case "datetime": {
      const day = DATETIME.exec(value)?.[1];
      return day !== undefined && isIsoDate(day) ? ok(value) : fail("invalid_filter_value");
    }
  }
}

function sortValue(sort: readonly SortSpec[], fields: readonly ServerField[]): Result<string> {
  if (sort.length > MAX_SORT_TERMS) return fail("too_many_sorts");
  const seen = new Set<string>();
  const terms: string[] = [];
  for (const { columnId, direction } of sort) {
    const field = findField(fields, columnId);
    if (field === undefined) return fail("field_not_allowed");
    if (!field.sortable) return fail("not_sortable");
    if (seen.has(columnId)) return fail("duplicate_sort");
    seen.add(columnId);
    terms.push(direction === "desc" ? `-${columnId}` : columnId);
  }
  return ok(terms.join(","));
}

function filterValue(field: ServerField, { op, value }: FilterSpec): Result<string> {
  if (op !== "in") {
    return typeof value === "string" ? checkScalar(field, value) : fail("invalid_filter_value");
  }
  if (value === null || typeof value === "string" || value.length === 0) {
    return fail("invalid_filter_value");
  }
  if (value.length > MAX_IN_VALUES) return fail("too_many_list_values");
  for (const item of value) {
    if (item.includes(",")) return fail("comma_in_list_value");
    const checked = checkScalar(field, item);
    if (!checked.ok) return checked;
  }
  return ok(value.join(","));
}

/** `columnId` doit être le nom du champ serveur. Les paramètres sont à encoder par `URLSearchParams`. */
export function toListQuery(
  sort: readonly SortSpec[],
  filters: readonly FilterSpec[],
  fields: readonly ServerField[],
): Result<QueryParams> {
  const params: [string, string][] = [];
  const order = sortValue(sort, fields);
  if (!order.ok) return order;
  if (order.value !== "") params.push(["sort", order.value]);
  if (filters.length > MAX_FILTERS) return fail("too_many_filters");
  const seen = new Set<string>();
  for (const filter of filters) {
    const { columnId, op } = filter;
    if (op === "between" || op === "empty" || op === "notempty") return fail("local_operator");
    const field = findField(fields, columnId);
    if (field === undefined) return fail("field_not_allowed");
    if (!field.ops.includes(op)) return fail("operator_not_allowed");
    const key = op === "eq" ? `filter[${columnId}]` : `filter[${columnId}][${op}]`;
    if (seen.has(key)) return fail("duplicate_filter");
    seen.add(key);
    const value = filterValue(field, filter);
    if (!value.ok) return value;
    params.push([key, value.value]);
  }
  if (params.some(([, value]) => length(value) > MAX_PARAM_LENGTH)) return fail("value_too_long");
  return ok(params);
}
