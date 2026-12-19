import { memo } from "react";
import { useTranslation } from "react-i18next";

import type { TableLanguage } from "../core";
import { cn } from "@/lib/utils";

import { CellEditor } from "../edit/CellEditor";
import type { EditorHandlers, EditView } from "../edit/notice";

import { displayCell } from "./display";
import { setBox, px } from "./geometry";
import { WarningIcon } from "./icons";
import { ROW_HEIGHT } from "./metrics";
import type { GridColumn } from "./types";

interface Props<Row> {
  readonly row: Row;
  /** Index dans les lignes affichées, à partir de 0. */
  readonly rowIndex: number;
  readonly selected: boolean;
  readonly selectable: boolean;
  /** Colonne active si cette ligne est la ligne active, sinon `null`. */
  readonly activeColumn: number | null;
  readonly columns: readonly GridColumn<Row>[];
  readonly language: TableLanguage;
  readonly template: string;
  readonly minWidth: number;
  readonly onFocusCell: (row: number, column: number) => void;
  readonly onToggle: (rowIndex: number, range: boolean) => void;
  /** E7c : éditeur ouvert dans cette ligne (sinon `null`) et ses gestionnaires. */
  readonly editing: EditView | null;
  readonly editor: EditorHandlers;
  /** E7c : colonnes de la plage de cellules sur cette ligne (`rangeFrom` > `rangeTo` : aucune). Des nombres, pour la mémoïsation. */
  readonly rangeFrom: number;
  readonly rangeTo: number;
  readonly cellSelection: boolean;
}

const CELL = cn("flex min-w-0 items-center px-3 text-t-tableau");

function GridRowView<Row>(props: Props<Row>) {
  const { row, rowIndex, selected, selectable, activeColumn, columns, language, template, minWidth } = props;
  const { onFocusCell, onToggle, editing, editor, rangeFrom, rangeTo, cellSelection } = props;
  const { t } = useTranslation();
  const offset = selectable ? 2 : 1;
  return (
    <div
      role="row"
      aria-rowindex={rowIndex + 2}
      aria-selected={selectable ? selected : undefined}
      className={cn(
        "absolute left-0 grid w-full items-center border-b border-l-2 border-filet text-texte",
        selected ? "border-l-titre bg-selection-fond" : "border-l-transparent",
        !selected && rowIndex % 2 === 1 && "bg-gris-brume/40",
      )}
      ref={(node) => {
        setBox(node, { top: px(rowIndex * ROW_HEIGHT), height: px(ROW_HEIGHT), "grid-template-columns": template, "min-width": px(minWidth) });
      }}
    >
      {selectable && (
        <div
          role="gridcell"
          aria-colindex={1}
          data-cell={`${String(rowIndex)}:-1`}
          tabIndex={activeColumn === -1 ? 0 : -1}
          onFocus={() => {
            onFocusCell(rowIndex, -1);
          }}
          className={cn(CELL, "justify-center")}
        >
          <input
            type="checkbox"
            tabIndex={-1}
            aria-label={t("dataTable.selectRow", { row: rowIndex + 1 })}
            checked={selected}
            onChange={(event) => {
              const native = event.nativeEvent;
              onToggle(rowIndex, native instanceof MouseEvent && native.shiftKey);
            }}
          />
        </div>
      )}
      {columns.map((column, index) => {
        const display = displayCell(column, row, language);
        const content = column.cell?.({ row, rowIndex, column, value: display.value, text: display.text, language }) ?? display.text;
        const editorHere = editing?.column === index ? editing : null;
        const inRange = index >= rangeFrom && index <= rangeTo;
        return (
          <div
            key={column.id}
            role="gridcell"
            aria-colindex={index + offset}
            aria-invalid={display.invalid ? true : undefined}
            aria-selected={cellSelection ? inRange : undefined}
            data-edit={editorHere === null ? undefined : editorHere.sending ? "sending" : editorHere.problem === null ? "editing" : "problem"}
            data-cell={`${String(rowIndex)}:${String(index)}`}
            tabIndex={activeColumn === index ? 0 : -1}
            onFocus={() => {
              onFocusCell(rowIndex, index);
            }}
            className={cn(CELL, "gap-1 truncate", display.numeric && "justify-end tabular-nums", inRange && "bg-selection-fond underline decoration-dotted")}
          >
            {editorHere === null ? content : <CellEditor column={column} rowIndex={rowIndex} view={editorHere} handlers={editor} />}
            {editorHere === null && display.invalid && (
              <>
                <WarningIcon />
                <span className="sr-only">{t("dataTable.invalidValue")}</span>
              </>
            )}
          </div>
        );
      })}
    </div>
  );
}

/** Mémoïsée : changer la sélection ou la cellule active ne refait que les lignes concernées. */
export const GridRow = memo(GridRowView) as typeof GridRowView;
