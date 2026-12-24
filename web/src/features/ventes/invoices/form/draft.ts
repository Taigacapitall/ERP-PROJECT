// Saisie d'un brouillon : contrôle de FORME et traduction vers le contrat de l'API. Aucun total,
// aucune TVA, aucune règle métier (R4) : le serveur décide.
import { parseEdit } from "@/components/data-table/edit/value";

import type { InvoiceDraft, InvoiceLineDraft } from "../../api";
import { isZeroAmount } from "../../money";

import { LineSheet, type Line, type LineField } from "./lines";

export type Currency = "USD" | "CDF";
export type HeaderField = "customer" | "currency" | "invoiceDate" | "dueDate" | "lines";
/** Codes traduits par l'écran. `server` : champ refusé par le serveur. */
export type IssueCode = "required" | "not_positive" | "negative" | "invalid_number" | "server";

export interface Issues {
  readonly header: Partial<Record<HeaderField, IssueCode>>;
  /** Par clé de ligne. */
  readonly lines: Readonly<Record<number, Partial<Record<LineField, IssueCode>>>>;
}

export const NO_ISSUES: Issues = { header: {}, lines: {} };

export interface DraftValues {
  readonly customerId: string;
  /** `null` : laissée au serveur (devise préférée du client). */
  readonly currency: Currency | null;
  readonly invoiceDate: string;
  readonly dueDate: string;
}

export type BuildResult =
  | { readonly ok: true; readonly payload: InvoiceDraft; readonly lineKeys: readonly number[] }
  | { readonly ok: false; readonly issues: Issues };

type Parsed = { readonly value: string } | { readonly issue: IssueCode };

export class InvoiceDraftBuilder {
  constructor(
    private readonly language: "fr" | "en",
    /** `null` : le serveur applique son groupe par défaut. */
    private readonly defaultTaxGroup: string | null,
  ) {}

  build(values: DraftValues, sheet: LineSheet): BuildResult {
    const header: Partial<Record<HeaderField, IssueCode>> = {};
    if (values.customerId === "") header.customer = "required";
    if (values.invoiceDate === "") header.invoiceDate = "required";
    if (values.dueDate === "") header.dueDate = "required";

    const filled = sheet.lines.filter((line) => !LineSheet.isBlank(line));
    if (filled.length === 0) header.lines = "required";

    const issues: Record<number, Partial<Record<LineField, IssueCode>>> = {};
    const lines = filled.map((line) => {
      const result = this.line(line, values.currency);
      if (Object.keys(result.issues).length > 0) issues[line.key] = result.issues;
      return result.draft;
    });

    if (Object.keys(header).length > 0 || Object.keys(issues).length > 0) {
      return { ok: false, issues: { header, lines: issues } };
    }
    return {
      ok: true,
      lineKeys: filled.map((line) => line.key),
      payload: {
        customer_id: values.customerId,
        currency: values.currency,
        invoice_date: values.invoiceDate,
        due_date: values.dueDate,
        lines,
      },
    };
  }

  private line(line: Line, currency: Currency | null) {
    const issues: Partial<Record<LineField, IssueCode>> = {};
    const take = (field: LineField, parsed: Parsed): string => {
      if ("issue" in parsed) {
        issues[field] = parsed.issue;
        return "";
      }
      return parsed.value;
    };
    if (line.designation.trim() === "") issues.designation = "required";
    const quantity = take("quantity", this.number(line.quantity, null));
    if (issues.quantity === undefined && (isZeroAmount(quantity) || quantity.startsWith("-"))) {
      issues.quantity = "not_positive";
    }
    const unitPrice = take("unitPrice", this.number(line.unitPrice, currency));
    if (unitPrice.startsWith("-")) issues.unitPrice = "negative";
    const discount = line.discount.trim() === "" ? "0" : take("discount", this.number(line.discount, null));
    if (discount.startsWith("-")) issues.discount = "negative";

    const draft: InvoiceLineDraft = {
      item_code: line.itemCode.trim() === "" ? null : line.itemCode.trim(),
      designation: line.designation.trim(),
      quantity,
      unit_price_ht: unitPrice,
      discount_percent: discount,
      tax_group: line.taxGroup === "" ? this.defaultTaxGroup : line.taxGroup,
    };
    return { draft, issues };
  }

  private number(input: string, currency: Currency | null): Parsed {
    if (input.trim() === "") return { issue: "required" };
    const parsed = parseEdit<null>(
      {
        id: "value",
        header: "",
        type: "amount",
        editable: true,
        accessor: () => null,
        ...(currency === null ? {} : { currency: () => currency }),
      },
      null,
      input,
      this.language,
    );
    return parsed.ok && parsed.value.kind === "amount" ? { value: parsed.value.value } : { issue: "invalid_number" };
  }
}

const HEADER_POINTERS: Readonly<Record<string, HeaderField>> = {
  customer_id: "customer",
  currency: "currency",
  invoice_date: "invoiceDate",
  due_date: "dueDate",
  lines: "lines",
};

const LINE_POINTERS: Readonly<Record<string, LineField>> = {
  designation: "designation",
  quantity: "quantity",
  unit_price_ht: "unitPrice",
  discount_percent: "discount",
  tax_group: "taxGroup",
  item_code: "itemCode",
};

/** Relie les `errors[].pointer` d'un 422 aux champs. Un pointeur inconnu reste couvert par le message général. */
export function issuesFromServer(
  errors: readonly { readonly pointer: string }[],
  lineKeys: readonly number[],
): Issues {
  const header: Partial<Record<HeaderField, IssueCode>> = {};
  const lines: Record<number, Partial<Record<LineField, IssueCode>>> = {};
  for (const { pointer } of errors) {
    const parts = pointer.split("/").filter((part) => part !== "");
    if (parts[0] === "body") parts.shift();
    const [name = "", index, field] = parts;
    const key = name === "lines" && index !== undefined ? lineKeys[Number(index)] : undefined;
    const lineField = field === undefined ? undefined : LINE_POINTERS[field];
    if (key !== undefined && lineField !== undefined) {
      lines[key] = { ...lines[key], [lineField]: "server" };
    } else {
      const target = HEADER_POINTERS[name];
      if (target !== undefined) header[target] = "server";
    }
  }
  return { header, lines };
}

/** Aide de saisie (jamais imposée) : date de facture + délai du client, en jours calendaires. */
export function suggestedDueDate(invoiceDate: string, days: number): string | null {
  const [year, month, day] = invoiceDate.split("-").map(Number);
  if (year === undefined || month === undefined || day === undefined) return null;
  return new Date(Date.UTC(year, month - 1, day + days)).toISOString().slice(0, 10);
}

export function today(now: Date = new Date()): string {
  const two = (value: number) => String(value).padStart(2, "0");
  return `${String(now.getFullYear())}-${two(now.getMonth() + 1)}-${two(now.getDate())}`;
}
