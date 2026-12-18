import { useTranslation } from "react-i18next";

import type { FilterSpec, SortSpec } from "../core";
import { cn } from "@/lib/utils";

import type { Capability } from "./capabilities";
import { setBox, px } from "./geometry";
import { FilterIcon, SortIcon } from "./icons";
import { HEADER_HEIGHT } from "./metrics";
import type { SelectionState } from "./selection";
import type { GridColumn } from "./types";

interface Props<Row> {
  readonly columns: readonly GridColumn<Row>[];
  readonly capabilities: readonly Capability[];
  readonly sort: readonly SortSpec[];
  readonly filters: readonly FilterSpec[];
  readonly selectable: boolean;
  readonly selection: SelectionState;
  /** Colonne active si la ligne active est l'en-tête, sinon `null`. */
  readonly activeColumn: number | null;
  readonly template: string;
  readonly minWidth: number;
  readonly onSort: (index: number, additive: boolean) => void;
  readonly onOpenFilter: (index: number) => void;
  readonly onToggleAll: () => void;
  readonly onFocusCell: (row: number, column: number) => void;
}

const CELL = cn(
  "flex min-w-0 items-center gap-1 border-b border-filet bg-entete-tableau px-3 text-t-tableau font-semibold text-titre select-none",
);

export function GridHeader<Row>(props: Props<Row>) {
  const { columns, capabilities, sort, filters, selectable, selection, activeColumn, template, minWidth } = props;
  const { onSort, onOpenFilter, onToggleAll, onFocusCell } = props;
  const { t } = useTranslation();
  const offset = selectable ? 2 : 1;
  return (
    <div
      role="row"
      aria-rowindex={1}
      className="sticky top-0 z-10 grid border-l-2 border-l-transparent"
      ref={(node) => {
        setBox(node, { "grid-template-columns": template, "min-width": px(minWidth), height: px(HEADER_HEIGHT) });
      }}
    >
      {selectable && (
        <div
          role="columnheader"
          aria-colindex={1}
          data-cell="-1:-1"
          tabIndex={activeColumn === -1 ? 0 : -1}
          onFocus={() => {
            onFocusCell(-1, -1);
          }}
          className={cn(CELL, "justify-center")}
        >
          <input
            type="checkbox"
            tabIndex={-1}
            aria-label={t("dataTable.selectAll")}
            checked={selection === "all"}
            ref={(node) => {
              if (node !== null) node.indeterminate = selection === "some";
            }}
            onChange={onToggleAll}
          />
        </div>
      )}
      {columns.map((column, index) => {
        const capability = capabilities[index];
        const position = sort.findIndex((term) => term.columnId === column.id);
        const term = sort[position];
        const sortable = capability?.sortable === true;
        const filterable = (capability?.ops.length ?? 0) > 0;
        const filtered = filters.some((filter) => filter.columnId === column.id);
        const ariaSort = sortable
          ? term === undefined
            ? "none"
            : term.direction === "asc"
              ? "ascending"
              : "descending"
          : undefined;
        return (
          <div
            key={column.id}
            role="columnheader"
            aria-colindex={index + offset}
            aria-sort={ariaSort}
            data-cell={`-1:${String(index)}`}
            tabIndex={activeColumn === index ? 0 : -1}
            onFocus={() => {
              onFocusCell(-1, index);
            }}
            onClick={sortable ? (event) => {
              onSort(index, event.shiftKey);
            } : undefined}
            className={cn(CELL, column.type === "amount" && "justify-end", sortable && "cursor-pointer")}
          >
            <span className="truncate">{column.header}</span>
            {term !== undefined && (
              <span className="inline-flex items-center">
                <SortIcon direction={term.direction} />
                {sort.length > 1 && <span className="text-t-legende">{position + 1}</span>}
              </span>
            )}
            {filterable && (
              <button
                type="button"
                tabIndex={-1}
                aria-label={t(filtered ? "dataTable.filter.active" : "dataTable.filter.open", { column: column.header })}
                onClick={(event) => {
                  event.stopPropagation();
                  onOpenFilter(index);
                }}
                className="ml-auto inline-flex size-6 cursor-pointer items-center justify-center rounded-champ text-icone hover:bg-gris-brume"
              >
                <FilterIcon active={filtered} />
              </button>
            )}
          </div>
        );
      })}
    </div>
  );
}
