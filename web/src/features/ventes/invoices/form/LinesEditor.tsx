import { useEffect, useRef, type ClipboardEvent, type KeyboardEvent } from "react";
import { useTranslation } from "react-i18next";

import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

import type { IssueCode } from "./draft";
import { isBlock, MAX_LINES, type Line, type LineField, type PasteColumn } from "./lines";
import type { InvoiceDraftState } from "./useInvoiceDraft";

const COLUMN = "col";

const cellClass = cn("min-h-9 w-full rounded-champ border border-bordure-champ bg-surface px-2 text-t-tableau text-texte");

interface CellSpec {
  readonly field: LineField;
  readonly numeric: boolean;
  readonly paste: PasteColumn | null;
  readonly width: string;
}

const CELLS: readonly CellSpec[] = [
  { field: "designation", numeric: false, paste: "designation", width: "min-w-48" },
  { field: "quantity", numeric: true, paste: "quantity", width: "w-20" },
  { field: "unitPrice", numeric: true, paste: "unitPrice", width: "w-32" },
  { field: "discount", numeric: true, paste: "discount", width: "w-20" },
  { field: "itemCode", numeric: false, paste: null, width: "w-28" },
];

/** Saisie façon tableur : Tab entre cellules, Entrée = ligne suivante, Ctrl+Entrée = nouvelle ligne. */
export function LinesEditor({ draft }: { readonly draft: InvoiceDraftState }) {
  const { t } = useTranslation();
  const table = useRef<HTMLTableElement>(null);
  const { lines } = draft.sheet;
  /** Cellule à atteindre dès que la ligne ajoutée est rendue. */
  const pending = useRef<string | null>(null);

  const focusCell = (cell: string) => {
    table.current?.querySelector<HTMLElement>(`[data-cell="${cell}"]`)?.focus();
  };

  useEffect(() => {
    if (pending.current === null) return;
    focusCell(pending.current);
    pending.current = null;
  }, [lines.length]);

  const onKeyDown = (event: KeyboardEvent<HTMLElement>, row: number, field: LineField) => {
    if (event.key !== "Enter") return;
    event.preventDefault(); // Entrée ne soumet jamais le formulaire depuis une ligne
    if (event.ctrlKey || event.metaKey || row === lines.length - 1) {
      if (draft.sheet.full) return;
      pending.current = `${String(lines.length)}-${event.ctrlKey || event.metaKey ? "designation" : field}`;
      draft.addLine();
    } else {
      focusCell(`${String(row + 1)}-${field}`);
    }
  };

  const onPaste = (event: ClipboardEvent<HTMLInputElement>, row: number, column: PasteColumn | null) => {
    const text = event.clipboardData.getData("text/plain");
    if (column === null || !isBlock(text)) return;
    event.preventDefault();
    draft.paste(row, column, text);
  };

  const message = (code: IssueCode) => t(`ventes.invoiceForm.issue.${code}`);

  const describe = (line: Line, field: LineField) => {
    const code = draft.issues.lines[line.key]?.[field];
    const id = `line-${String(line.key)}-${field}-error`;
    return {
      code,
      id,
      props: code === undefined ? {} : { "aria-invalid": true, "aria-describedby": id },
    };
  };

  const error = (code: IssueCode | undefined, id: string) =>
    code === undefined ? null : (
      <p id={id} role="alert" className="text-t-legende font-semibold text-titre">
        {message(code)}
      </p>
    );

  return (
    <div className="flex flex-col gap-2">
      <div className="overflow-x-auto">
        <table ref={table} className="w-full border-collapse text-left">
          <caption className="text-left text-t-legende text-texte-secondaire">{t("ventes.invoiceForm.hint")}</caption>
          <thead>
            <tr className="text-t-legende text-titre">
              {CELLS.map((cell) => (
                <th key={cell.field} scope={COLUMN} className="p-1 font-semibold">
                  {t(`ventes.invoiceForm.line.${cell.field}`)}
                </th>
              ))}
              <th scope={COLUMN} className="p-1 font-semibold">
                {t("ventes.invoiceForm.line.taxGroup")}
              </th>
              <th scope={COLUMN} className="p-1">
                <span className="sr-only">{t("ventes.invoiceForm.line.actions")}</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {lines.map((line, row) => {
              const tax = describe(line, "taxGroup");
              const name = (field: LineField) =>
                t("ventes.invoiceForm.cell", { column: t(`ventes.invoiceForm.line.${field}`), line: row + 1 });
              return (
                <tr key={line.key} className="align-top">
                  {CELLS.map((cell) => {
                    const state = describe(line, cell.field);
                    return (
                      <td key={cell.field} className="p-1">
                        <input
                          className={cn(cellClass, cell.width, cell.numeric && "text-right tabular-nums")}
                          aria-label={name(cell.field)}
                          inputMode={cell.numeric ? "decimal" : undefined}
                          data-cell={`${String(row)}-${cell.field}`}
                          value={line[cell.field]}
                          {...state.props}
                          onChange={(event) => {
                            draft.setCell(line.key, cell.field, event.target.value);
                          }}
                          onKeyDown={(event) => {
                            onKeyDown(event, row, cell.field);
                          }}
                          onPaste={(event) => {
                            onPaste(event, row, cell.paste);
                          }}
                        />
                        {error(state.code, state.id)}
                      </td>
                    );
                  })}
                  <td className="p-1">
                    <select
                      className={cn(cellClass, "min-w-24")}
                      aria-label={name("taxGroup")}
                      data-cell={`${String(row)}-taxGroup`}
                      value={line.taxGroup === "" ? (draft.defaultTaxGroup ?? "") : line.taxGroup}
                      {...tax.props}
                      onChange={(event) => {
                        draft.setCell(line.key, "taxGroup", event.target.value);
                      }}
                    >
                      {draft.groups.length === 0 ? (
                        <option value="">{t("ventes.invoiceForm.defaultTax")}</option>
                      ) : (
                        draft.groups.map((group) => (
                          <option key={group.code} value={group.code}>
                            {t("ventes.invoiceForm.taxOption", { code: group.code, label: group.label })}
                          </option>
                        ))
                      )}
                    </select>
                    {error(tax.code, tax.id)}
                  </td>
                  <td className="p-1">
                    <Button
                      variant="contour"
                      aria-label={t("ventes.invoiceForm.removeLine", { line: row + 1 })}
                      onClick={() => {
                        draft.removeLine(line.key);
                      }}
                    >
                      {t("ventes.invoiceForm.removeMark")}
                    </Button>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {draft.pasteProblem !== null && (
        <p role="alert" className="text-t-corps text-titre">
          {t(`ventes.invoiceForm.paste.${draft.pasteProblem}`, { max: MAX_LINES })}
        </p>
      )}
      {draft.issues.header.lines !== undefined && (
        <p role="alert" tabIndex={-1} aria-invalid className="text-t-corps text-titre">
          {t("ventes.invoiceForm.noLines")}
        </p>
      )}
      <div>
        <Button variant="contour" disabled={draft.sheet.full} onClick={draft.addLine}>
          {t("ventes.invoiceForm.addLine")}
        </Button>
      </div>
    </div>
  );
}
