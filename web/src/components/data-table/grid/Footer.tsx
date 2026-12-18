import { useTranslation } from "react-i18next";

import type { Total, TableLanguage } from "../core";

import { displayMoney } from "./display";
import type { GridColumn, GridMode } from "./types";

interface Props<Row> {
  readonly columns: readonly GridColumn<Row>[];
  readonly mode: GridMode;
  readonly language: TableLanguage;
  readonly rowCount: number;
  readonly totalCount: number | undefined;
  readonly hasMore: boolean;
  readonly loading: boolean;
  readonly selectable: boolean;
  readonly selectedCount: number;
  readonly totals: readonly Total[];
  readonly onLoadMore: () => void;
}

/** Compteurs honnêtes (lignes chargées, jamais présentées comme le total) et totaux par devise. */
export function Footer<Row>(props: Props<Row>) {
  const { columns, mode, language, rowCount, totalCount, hasMore, loading, selectable, selectedCount, totals, onLoadMore } = props;
  const { t } = useTranslation();
  const number = new Intl.NumberFormat(language);
  const count = number.format(rowCount);
  const partial = mode === "server" && hasMore;
  const counter =
    mode === "local"
      ? t("dataTable.footer.displayed", { rows: count })
      : totalCount === undefined
        ? t("dataTable.footer.loaded", { rows: count })
        : t("dataTable.footer.loadedOf", { rows: count, total: number.format(totalCount) });
  return (
    <div role="group" aria-label={t("dataTable.footer.label")} className="flex flex-col gap-2 text-t-legende text-texte-secondaire">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
        <span>{counter}</span>
        {selectable && <span>{t("dataTable.footer.selected", { selected: number.format(selectedCount) })}</span>}
        {partial && (
          <button
            type="button"
            disabled={loading}
            onClick={onLoadMore}
            className="cursor-pointer rounded-pilule border border-bordure-champ bg-surface px-3 py-1 text-titre disabled:opacity-50"
          >
            {t("dataTable.loadMore")}
          </button>
        )}
      </div>
      {totals.length > 0 && (
        <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1 text-t-chiffres text-texte">
          <span className="font-semibold text-titre">{t("dataTable.totals.heading")}</span>
          {partial && <span className="text-t-legende">{t("dataTable.totals.loadedOnly")}</span>}
          <ul className="flex flex-wrap gap-x-4 gap-y-1">
            {totals.map((total) => {
              const column = columns.find((candidate) => candidate.id === total.columnId)?.header ?? total.columnId;
              const amount = displayMoney(total.total, total.currency, language);
              return (
                <li key={`${total.columnId}-${total.currency ?? ""}`}>
                  {total.currency === null
                    ? t("dataTable.totals.noCurrency", { column, amount })
                    : t("dataTable.totals.line", { column, currency: total.currency, amount })}
                  {total.invalidCount > 0 && (
                    <span className="text-t-legende"> {t("dataTable.totals.invalid", { invalid: String(total.invalidCount) })}</span>
                  )}
                </li>
              );
            })}
          </ul>
        </div>
      )}
    </div>
  );
}
