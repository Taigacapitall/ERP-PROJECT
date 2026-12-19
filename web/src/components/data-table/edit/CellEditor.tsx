import { useLayoutEffect, useRef } from "react";
import { useTranslation } from "react-i18next";

import { cn } from "@/lib/utils";

import type { GridColumn } from "../grid/types";
import { WarningIcon } from "../grid/icons";

import type { EditorHandlers, EditView } from "./notice";

interface Props<Row> {
  readonly column: GridColumn<Row>;
  readonly rowIndex: number;
  readonly view: EditView;
  readonly handlers: EditorHandlers;
}

const FIELD = cn(
  "min-w-0 flex-1 rounded-champ border border-bordure-champ bg-surface px-2 py-0.5 text-t-tableau text-texte",
);

/** Éditeur natif de cellule : un vrai `input` (texte, montant, date) ou `select` (liste), jamais `contenteditable`. */
export function CellEditor<Row>({ column, rowIndex, view, handlers }: Props<Row>) {
  const { t } = useTranslation();
  const ref = useRef<HTMLInputElement & HTMLSelectElement>(null);
  useLayoutEffect(() => {
    const node = ref.current;
    if (node === null) return;
    node.focus();
    if (node instanceof HTMLInputElement) node.setSelectionRange(node.value.length, node.value.length);
  }, []);
  const common = {
    "aria-label": t("dataTable.edit.editorLabel", { column: column.header, row: rowIndex + 1 }),
    "aria-invalid": view.problem === null ? undefined : true,
    "aria-describedby": view.describedBy ?? undefined,
    "aria-busy": view.sending ? true : undefined,
    onKeyDown: handlers.onKeyDown,
    onBlur: handlers.onBlur,
    className: cn(FIELD, view.problem !== null && "border-2 border-titre", view.sending && "opacity-60"),
  };
  return (
    <>
      {column.type === "enum" ? (
        <select
          ref={ref}
          {...common}
          value={view.draft}
          disabled={false}
          onChange={(event) => {
            if (!view.sending) handlers.onChange(event.target.value);
          }}
        >
          {column.clearable === true && <option value="">{t("dataTable.edit.noValue")}</option>}
          {(column.options ?? []).map((option) => (
            <option key={option.value} value={option.value}>{option.label}</option>
          ))}
        </select>
      ) : (
        <input
          ref={ref}
          {...common}
          type="text"
          inputMode={column.type === "amount" ? "decimal" : undefined}
          autoComplete="off"
          value={view.draft}
          readOnly={view.sending}
          onChange={(event) => {
            handlers.onChange(event.target.value);
          }}
        />
      )}
      {view.problem !== null && <WarningIcon />}
      {view.sending && <span className="sr-only">{t("dataTable.edit.notice.sending")}</span>}
    </>
  );
}
