import { defaultRangeExtractor, useVirtualizer, type Range } from "@tanstack/react-virtual";
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type KeyboardEvent } from "react";
import { useTranslation } from "react-i18next";

import { DEFAULT_LANGUAGE, isLanguage } from "@/i18n";
import { cn } from "@/lib/utils";

import { remapColumnIndex, sameIds } from "./columns/remap";
import { RESIZE_STEP } from "./columns/state";
import { filterRows, toListQuery, type ErrorCode, type FilterSpec, type ServerField } from "./core";
import { PasteConfirm } from "./edit/PasteConfirm";
import { EditStatus } from "./edit/EditStatus";
import { useEditGrid } from "./edit/use-edit-grid";
import { Announcer, type Change } from "./grid/Announcer";
import { capabilities } from "./grid/capabilities";
import { FilterPanel } from "./grid/FilterPanel";
import { Footer } from "./grid/Footer";
import { GridHeader } from "./grid/GridHeader";
import { GridRow } from "./grid/GridRow";
import { px, setBox } from "./grid/geometry";
import { DEFAULT_VIEWPORT, HEADER_HEIGHT, layout, MIN_COLUMN_WIDTH, OVERSCAN, ROW_HEIGHT } from "./grid/metrics";
import { buildQuery, buildView, hasMixedCurrencies } from "./grid/model";
import { cellId, navigate, parseCellId } from "./grid/navigation";
import { selectionState, selectRange, toggleAll, toggleRow } from "./grid/selection";
import { ShortcutsDialog } from "./grid/ShortcutsDialog";
import { toggleSort } from "./grid/sort-state";
import { Toolbar } from "./grid/Toolbar";
import type { DataTableProps, GridPosition, QueryState } from "./grid/types";
import { useLoadMore } from "./grid/use-load-more";
import { useSelection } from "./grid/use-selection";
import { useStableCallback } from "./grid/use-stable-callback";

const NO_FIELDS: readonly ServerField[] = [];
const NO_SORT: QueryState["sort"] = [];
const NO_FILTERS: readonly FilterSpec[] = [];
const NO_OFFSETS: readonly number[] = [];

type Panel = { readonly kind: "filter"; readonly columnId: string } | { readonly kind: "help" };

/**
 * Grille de données façon tableur : affichage virtualisé, tri, filtres, totaux par devise, sélection de lignes,
 * clavier et ARIA. Tout le calcul vient du noyau d'E7a ; ici, aucune règle métier. Le parent donne la hauteur
 * (`className`) ; par défaut 32 rem.
 */
export function DataTable<Row>(props: DataTableProps<Row>) {
  const { label, columns, rows, getRowId, mode = "local", serverFields = NO_FIELDS, className } = props;
  const { selectable = false, loading = false, hasMore = false, totalCount, cursor, onLoadMore } = props;
  const { onQueryChange, onActiveCellChange, initialViewport, hiddenColumns, onColumnResize } = props;
  const frozenOffsets = props.frozenOffsets ?? NO_OFFSETS;
  const { t, i18n } = useTranslation();
  const language = isLanguage(i18n.language) ? i18n.language : DEFAULT_LANGUAGE;

  const [query, setQuery] = useState<QueryState>({ sort: props.defaultSort ?? NO_SORT, filters: props.defaultFilters ?? NO_FILTERS });
  const [queryError, setQueryError] = useState<ErrorCode | null>(null);
  const [active, setActive] = useState<GridPosition>({ row: -1, column: selectable ? -1 : 0 });
  const [panel, setPanel] = useState<Panel | null>(null);
  const [change, setChange] = useState<Change | null>(null);
  const { selection, commit } = useSelection(props.selection, props.onSelectionChange);

  const scrollRef = useRef<HTMLDivElement>(null);
  const focusPending = useRef(false);
  const hadFocus = useRef(false);
  const restoreTarget = useRef<HTMLElement | null>(null);
  const restorePending = useRef(false);
  const anchorId = useRef<string | null>(null);

  // E7d : le tri et les filtres des colonnes MASQUÉES restent appliqués ; les totaux ne portent que sur les colonnes affichées.
  const queryColumns = useMemo(
    () => (hiddenColumns === undefined || hiddenColumns.length === 0 ? columns : [...columns, ...hiddenColumns]),
    [columns, hiddenColumns],
  );
  const computed = useMemo(() => buildView(rows, queryColumns, query, mode, language), [rows, queryColumns, query, mode, language]);
  const view = useMemo(
    () => (queryColumns === columns ? computed : { ...computed, totals: computed.totals.filter((total) => columns.some((column) => column.id === total.columnId)) }),
    [computed, queryColumns, columns],
  );
  const displayed = view.rows;
  const rowCount = displayed.length;
  const caps = useMemo(() => capabilities(columns, mode, serverFields), [columns, mode, serverFields]);
  const grid = useMemo(() => layout(columns, selectable), [columns, selectable]);
  const ids = useMemo(() => displayed.map(getRowId), [displayed, getRowId]);

  const minColumn = selectable ? -1 : 0;
  const maxColumn = columns.length - 1;
  const activeRow = Math.min(active.row, rowCount - 1);
  const activeColumn = Math.min(Math.max(active.column, minColumn), maxColumn);

  // E7d : quand l'ensemble des colonnes affichées change (masquer, figer), la cellule active SUIT sa colonne par
  // identifiant ; si elle a disparu, la plus proche prend le relais. Dérivé pendant le rendu (aucun état périmé).
  const columnIds = useMemo(() => columns.map((column) => column.id), [columns]);
  const columnKey = columnIds.join("\u0000");
  const [seenIds, setSeenIds] = useState(columnIds);
  const [remapped, setRemapped] = useState<GridPosition | null>(null);
  if (seenIds !== columnIds && !sameIds(seenIds, columnIds)) {
    setSeenIds(columnIds);
    const nextColumn = remapColumnIndex(seenIds, columnIds, active.column);
    if (nextColumn !== active.column) {
      setActive({ row: active.row, column: nextColumn });
      setRemapped({ row: Math.min(active.row, rowCount - 1), column: nextColumn });
    }
  }

  const rangeExtractor = useCallback(
    (range: Range) => {
      const base = defaultRangeExtractor(range);
      // La ligne active reste montée même hors de la fenêtre : le focus ne se perd jamais.
      return activeRow < 0 || base.includes(activeRow) ? base : [...base, activeRow].sort((a, b) => a - b);
    },
    [activeRow],
  );
  // eslint-disable-next-line react-hooks/incompatible-library -- le virtualiseur rend des fonctions non mémoïsables ; usage prévu par la bibliothèque
  const virtualizer = useVirtualizer<HTMLDivElement, HTMLDivElement>({
    count: rowCount,
    getScrollElement: () => scrollRef.current,
    estimateSize: () => ROW_HEIGHT,
    overscan: OVERSCAN,
    scrollMargin: HEADER_HEIGHT,
    rangeExtractor,
    initialRect: initialViewport ?? DEFAULT_VIEWPORT,
    useFlushSync: false,
  });
  const items = virtualizer.getVirtualItems();
  const lastIndex = virtualizer.range?.endIndex ?? -1;
  const loadMore = useLoadMore({ hasMore, loading, rowCount, lastIndex, cursor, onLoadMore });

  // --- focus et défilement -------------------------------------------------------------------------
  const focusActive = useStableCallback(() => {
    const id = cellId({ row: activeRow, column: activeColumn });
    scrollRef.current?.querySelector<HTMLElement>(`[data-cell="${id}"]`)?.focus();
  });
  useLayoutEffect(() => {
    if (panel !== null || !restorePending.current) return;
    restorePending.current = false;
    const target = restoreTarget.current;
    restoreTarget.current = null;
    if (target?.isConnected === true) target.focus();
    else focusActive();
  }, [panel, focusActive]);

  // E7d : si le focus était dans la grille et que sa cellule a disparu avec la colonne, il passe à la cellule active.
  useLayoutEffect(() => {
    const grid = scrollRef.current;
    if (!hadFocus.current || grid === null || grid.contains(document.activeElement)) return;
    focusActive();
  }, [columnKey, focusActive]);
  const notifyActive = useStableCallback((position: GridPosition) => {
    onActiveCellChange?.(position);
  });
  useEffect(() => {
    if (remapped !== null) notifyActive(remapped);
  }, [remapped, notifyActive]);

  const scrollToRow = (row: number) => {
    const element = scrollRef.current;
    if (element === null || row < 0) return;
    const visible = element.clientHeight - HEADER_HEIGHT;
    const top = row * ROW_HEIGHT;
    if (top < element.scrollTop) element.scrollTop = top;
    else if (top + ROW_HEIGHT > element.scrollTop + visible) element.scrollTop = top + ROW_HEIGHT - visible;
  };
  const pageSizeNow = () =>
    Math.max(1, Math.floor(((scrollRef.current?.clientHeight ?? DEFAULT_VIEWPORT.height) - HEADER_HEIGHT) / ROW_HEIGHT));
  const moveTo = useStableCallback((next: GridPosition) => {
    if (next.row === activeRow && next.column === activeColumn) return;
    scrollToRow(next.row);
    focusPending.current = true;
    setActive(next);
    onActiveCellChange?.(next);
  });
  const headerWidth = (index: number) => {
    const measured = scrollRef.current?.querySelector<HTMLElement>(`[data-cell="-1:${String(index)}"]`)?.getBoundingClientRect().width ?? 0;
    return measured > 0 ? Math.round(measured) : (columns[index]?.width ?? MIN_COLUMN_WIDTH);
  };
  const resizeColumn = useStableCallback((index: number, width: number, phase: "move" | "end") => {
    const column = columns[index];
    if (column !== undefined) onColumnResize?.({ columnId: column.id, width, phase });
  });
  const resetColumnWidth = useStableCallback((index: number) => {
    const column = columns[index];
    if (column !== undefined) onColumnResize?.({ columnId: column.id, width: null, phase: "reset" });
  });
  const onFocusCell = useStableCallback((row: number, column: number) => {
    if (row === activeRow && column === activeColumn) return;
    setActive({ row, column });
    onActiveCellChange?.({ row, column });
  });

  // --- édition, plage, copier-coller (E7c) ---------------------------------------------------------
  const edit = useEditGrid({
    props,
    columns,
    rows: displayed,
    ids,
    getRowId,
    language,
    active: { row: activeRow, column: activeColumn },
    getLimits: () => ({ rowCount, minColumn, maxColumn, pageSize: pageSizeNow() }),
    moveTo,
    requestFocus: () => {
      focusPending.current = true;
    },
    scrollToRow,
  });
  const editRow = edit.editingRow;
  useLayoutEffect(() => {
    if (!focusPending.current) return;
    focusPending.current = false;
    focusActive();
  }, [activeRow, activeColumn, focusActive, editRow]);

  const openPanel = useStableCallback((next: Panel) => {
    restoreTarget.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    setPanel(next);
  });
  const closePanel = useStableCallback(() => {
    restorePending.current = true;
    setPanel(null);
  });

  // --- tri et filtres ------------------------------------------------------------------------------
  const applyQuery = useStableCallback((next: QueryState, changed: Change) => {
    const built = buildQuery(mode, next, serverFields);
    if (!built.ok) {
      setQueryError(built.code);
      return;
    }
    setQueryError(null);
    setQuery(next);
    setChange(changed);
    loadMore.reset();
    if (scrollRef.current !== null) scrollRef.current.scrollTop = 0;
    onQueryChange?.({ ...next, params: built.value });
  });
  const sortBy = useStableCallback((index: number, additive: boolean) => {
    const column = columns[index];
    if (column === undefined || caps[index]?.sortable !== true) return;
    const sort = toggleSort(query.sort, column.id, additive);
    const direction = sort.find((term) => term.columnId === column.id)?.direction ?? null;
    const mixed = mode === "local" && direction !== null && column.type === "amount" && hasMixedCurrencies(rows, column);
    applyQuery({ ...query, sort }, { kind: "sort", column: column.header, direction, mixed });
  });
  const setFilters = useStableCallback((filters: readonly FilterSpec[], changed: Change) => {
    applyQuery({ ...query, filters }, changed);
  });
  const validateFilter = (spec: FilterSpec): ErrorCode | null => {
    const local = filterRows([], columns, [spec], language);
    if (!local.ok) return local.code;
    if (mode === "local") return null;
    const others = query.filters.filter((filter) => filter.columnId !== spec.columnId);
    const remote = toListQuery([], [...others, spec], serverFields);
    return remote.ok ? null : remote.code;
  };
  const openFilter = useStableCallback((index: number) => {
    const column = columns[index];
    if (column !== undefined && (caps[index]?.ops.length ?? 0) > 0) openPanel({ kind: "filter", columnId: column.id });
  });

  // --- sélection ------------------------------------------------------------------------------------
  const toggleOne = useStableCallback((rowIndex: number, range: boolean) => {
    const id = ids[rowIndex];
    if (id === undefined) return;
    const from = range && anchorId.current !== null ? ids.indexOf(anchorId.current) : -1;
    if (from !== -1) {
      commit(selectRange(selection, ids, from, rowIndex));
      return;
    }
    anchorId.current = id;
    commit(toggleRow(selection, id));
  });
  const toggleEvery = useStableCallback(() => {
    commit(toggleAll(selection, ids));
  });

  // --- clavier --------------------------------------------------------------------------------------
  const onKeyDown = useStableCallback((event: KeyboardEvent<HTMLDivElement>) => {
    const { target } = event;
    if (!(target instanceof HTMLElement)) return;
    const position = parseCellId(target.dataset.cell);
    if (position === null) return; // un bouton ou une case ont leur propre clavier
    const { key, shiftKey, altKey } = event;
    const ctrl = event.ctrlKey || event.metaKey;
    const consume = () => {
      event.preventDefault();
    };
    if (key === "?") {
      consume();
      openPanel({ kind: "help" });
      return;
    }
    // E7c : sur une cellule de données, Ctrl+A, les flèches avec Maj, F2, Entrée, Suppr et la frappe sont à `edit`.
    // Ailleurs (en-tête, case) et pour les lignes cochées, rien ne change (E7b).
    if (edit.onKeyDown(event, position, selectable)) {
      consume();
      return;
    }
    if (selectable && ctrl && key.toLowerCase() === "a") {
      consume();
      toggleEvery();
      return;
    }
    // E7d : Ctrl + Maj + flèche gauche ou droite sur un en-tête = redimensionner la colonne d'un pas.
    if (onColumnResize !== undefined && position.row === -1 && position.column >= 0 && ctrl && shiftKey && (key === "ArrowLeft" || key === "ArrowRight")) {
      consume();
      const column = columns[position.column];
      if (column !== undefined) onColumnResize({ columnId: column.id, width: headerWidth(position.column) + (key === "ArrowRight" ? RESIZE_STEP : -RESIZE_STEP), phase: "key" });
      return;
    }
    if (position.row === -1) {
      if (altKey && key === "ArrowDown" && position.column >= 0) {
        consume();
        openFilter(position.column);
        return;
      }
      if (key === "Enter" || key === " ") {
        consume();
        if (position.column === -1) toggleEvery();
        else sortBy(position.column, shiftKey);
        return;
      }
    } else if (selectable && key === " ") {
      consume();
      toggleOne(position.row, shiftKey);
      return;
    }
    const next = navigate(position, key, ctrl, { rowCount, minColumn, maxColumn, pageSize: pageSizeNow() });
    if (next !== null) {
      consume();
      moveTo(next);
    }
  });

  const filterColumn = panel?.kind === "filter" ? columns.find((column) => column.id === panel.columnId) : undefined;
  const filterIndex = filterColumn === undefined ? -1 : columns.indexOf(filterColumn);
  const errorCode = view.error ?? queryError;
  const emptyText = loading ? t("dataTable.loading") : query.filters.length > 0 ? t("dataTable.emptyFiltered") : t("dataTable.empty");
  const rowTotal = mode === "local" ? rowCount : totalCount !== undefined ? totalCount : hasMore ? -1 : rowCount;

  return (
    <div className={cn("flex h-128 min-h-0 flex-col gap-2", className)}>
      <Toolbar
        columns={queryColumns}
        filters={query.filters}
        language={language}
        onRemove={(index) => {
          setFilters(query.filters.filter((_, i) => i !== index), { kind: "cleared" });
        }}
        onClearAll={() => {
          setFilters([], { kind: "cleared" });
        }}
        onOpenHelp={() => {
          openPanel({ kind: "help" });
        }}
      />
      {errorCode !== null && (
        <p role="alert" className="text-t-corps text-titre">{t(`dataTable.errors.${errorCode}`)}</p>
      )}
      <div className="relative min-h-0 flex-1">
        <div
          ref={scrollRef}
          role="grid"
          aria-label={label}
          aria-rowcount={rowTotal < 0 ? -1 : rowTotal + 1}
          aria-colcount={columns.length + (selectable ? 1 : 0)}
          aria-multiselectable={selectable ? true : undefined}
          aria-busy={loading}
          onKeyDown={onKeyDown}
          onFocus={() => {
            hadFocus.current = true;
          }}
          onBlur={(event) => {
            // Un élément retiré du DOM (colonne masquée) ne compte pas comme une perte de focus voulue.
            const inside = event.relatedTarget instanceof Node && event.currentTarget.contains(event.relatedTarget);
            if (event.target instanceof Node && event.target.isConnected && !inside) hadFocus.current = false;
          }}
          onCopy={edit.onCopy}
          onPaste={edit.onPaste}
          onMouseDown={edit.onMouseDown}
          onMouseOver={edit.onMouseOver}
          onDoubleClick={edit.onDoubleClick}
          className={cn("h-full overflow-auto rounded-champ border border-filet bg-surface", edit.cellSelection && "select-none")}
        >
          <GridHeader
            columns={columns}
            capabilities={caps}
            sort={query.sort}
            filters={query.filters}
            selectable={selectable}
            selection={selectionState(selection, ids)}
            activeColumn={activeRow === -1 ? activeColumn : null}
            template={grid.template}
            minWidth={grid.minWidth}
            onSort={sortBy}
            onOpenFilter={openFilter}
            onToggleAll={toggleEvery}
            onFocusCell={onFocusCell}
            frozen={frozenOffsets}
            {...(onColumnResize === undefined ? {} : { onResize: resizeColumn, onResetWidth: resetColumnWidth })}
          />
          <div
            role="rowgroup"
            className="relative"
            ref={(node) => {
              setBox(node, { height: px(rowCount * ROW_HEIGHT), "min-width": px(grid.minWidth) });
            }}
          >
            {items.map(({ index }) => {
              const row = displayed[index];
              const id = ids[index];
              if (row === undefined || id === undefined) return null;
              return (
                <GridRow
                  key={id}
                  row={row}
                  rowIndex={index}
                  selected={selection.has(id)}
                  selectable={selectable}
                  activeColumn={index === activeRow ? activeColumn : null}
                  columns={columns}
                  language={language}
                  template={grid.template}
                  minWidth={grid.minWidth}
                  onFocusCell={onFocusCell}
                  onToggle={toggleOne}
                  editing={index === edit.editingRow ? edit.editing : null}
                  editor={edit.handlers}
                  rangeFrom={edit.rowSpan(index)?.[0] ?? -1}
                  rangeTo={edit.rowSpan(index)?.[1] ?? -2}
                  cellSelection={edit.cellSelection}
                  frozen={frozenOffsets}
                />
              );
            })}
          </div>
        </div>
        {rowCount === 0 && (
          <div className="pointer-events-none absolute inset-x-0 top-[38px] flex justify-center p-6 text-t-corps text-texte-secondaire">
            {emptyText}
          </div>
        )}
      </div>
      <Footer
        columns={columns}
        mode={mode}
        language={language}
        rowCount={rowCount}
        totalCount={totalCount}
        hasMore={hasMore}
        loading={loading}
        selectable={selectable}
        selectedCount={selection.size}
        totals={view.totals}
        onLoadMore={loadMore.request}
      />
      <EditStatus notice={edit.notice} problem={edit.editing?.problem ?? null} messageId={edit.messageId} columns={columns} />
      <Announcer change={change} count={new Intl.NumberFormat(language).format(rowCount)} />
      {filterColumn !== undefined && (
        <FilterPanel
          column={filterColumn}
          ops={caps[filterIndex]?.ops ?? []}
          initial={query.filters.find((filter) => filter.columnId === filterColumn.id)}
          language={language}
          validate={validateFilter}
          onApply={(spec) => {
            setFilters([...query.filters.filter((filter) => filter.columnId !== spec.columnId), spec], { kind: "filter", column: filterColumn.header });
            closePanel();
          }}
          onClear={() => {
            setFilters(query.filters.filter((filter) => filter.columnId !== filterColumn.id), { kind: "cleared" });
            closePanel();
          }}
          onClose={closePanel}
        />
      )}
      {panel?.kind === "help" && <ShortcutsDialog onClose={closePanel} />}
      {edit.confirm !== null && (
        <PasteConfirm
          kind={edit.confirm.kind}
          cells={edit.confirm.plan.cellCount}
          rows={edit.confirm.plan.changes.length}
          onConfirm={edit.confirmPending}
          onCancel={edit.cancelPending}
        />
      )}
    </div>
  );
}
