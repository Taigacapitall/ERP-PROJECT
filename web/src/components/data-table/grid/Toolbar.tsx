import { useTranslation } from "react-i18next";

import type { FilterSpec, TableLanguage } from "../core";

import { cn } from "@/lib/utils";

import { filterSpecValues } from "./display";
import { CloseIcon, HelpIcon } from "./icons";
import { needsValue } from "./filter-spec";
import type { GridColumn } from "./types";

interface Props<Row> {
  readonly columns: readonly GridColumn<Row>[];
  readonly filters: readonly FilterSpec[];
  readonly language: TableLanguage;
  readonly onRemove: (index: number) => void;
  readonly onClearAll: () => void;
  readonly onOpenHelp: () => void;
}

const BUTTON = cn(
  "inline-flex cursor-pointer items-center gap-1 rounded-pilule border border-bordure-champ bg-surface px-3 py-1 text-t-legende text-titre hover:bg-entete-tableau",
);

/** Filtres actifs (visibles et effaçables) et aide des raccourcis. */
export function Toolbar<Row>({ columns, filters, language, onRemove, onClearAll, onOpenHelp }: Props<Row>) {
  const { t } = useTranslation();
  return (
    <div className="flex flex-wrap items-center gap-2">
      {filters.length > 0 && (
        <ul aria-label={t("dataTable.filter.list")} className="flex flex-wrap items-center gap-2">
          {filters.map((filter, index) => {
            const column = columns.find((candidate) => candidate.id === filter.columnId);
            if (column === undefined) return null;
            const operator = t(`dataTable.ops.${filter.op}`);
            const summary = needsValue(filter.op)
              ? t("dataTable.filter.chip", { column: column.header, operator, value: filterSpecValues(column, filter, language) })
              : t("dataTable.filter.chipNoValue", { column: column.header, operator });
            return (
              <li key={`${filter.columnId}-${String(index)}`}>
                <button
                  type="button"
                  aria-label={t("dataTable.filter.clearOne", { filter: summary })}
                  onClick={() => {
                    onRemove(index);
                  }}
                  className={BUTTON}
                >
                  <span>{summary}</span>
                  <CloseIcon />
                </button>
              </li>
            );
          })}
        </ul>
      )}
      {filters.length > 1 && (
        <button type="button" onClick={onClearAll} className={BUTTON}>
          {t("dataTable.filter.clearAll")}
        </button>
      )}
      <button type="button" aria-label={t("dataTable.help.open")} onClick={onOpenHelp} className={cn(BUTTON, "ml-auto")}>
        <HelpIcon />
      </button>
    </div>
  );
}
