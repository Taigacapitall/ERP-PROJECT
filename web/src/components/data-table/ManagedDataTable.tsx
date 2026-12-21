import { useEffect, useMemo, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import { DEFAULT_LANGUAGE, isLanguage } from "@/i18n";
import { cn } from "@/lib/utils";

import { ColumnsMenu } from "./columns/ColumnsMenu";
import { hiddenQuery } from "./columns/hidden";
import { isHidden, normalizeLayout, planColumns, setWidth, toggleFrozen, toggleHidden } from "./columns/state";
import type { ColumnLayout, ManagedColumn } from "./columns/types";
import type { FilterSpec, SortSpec, TableLanguage } from "./core";
import { DataTable } from "./DataTable";
import { ExportMenu } from "./export/ExportMenu";
import type { ExportErrorCode, ExportProps } from "./export/types";
import { useExport, type ExportEvent } from "./export/use-export";
import { buildQuery, buildView } from "./grid/model";
import type { ColumnResize, DataTableProps, GridMode, QueryChange, QueryState } from "./grid/types";
import { useStableCallback } from "./grid/use-stable-callback";
import { resolveBoot, type Boot } from "./views/boot";
import { sessionViewStore } from "./views/local-store";
import { createView, deleteView, findView, overwriteView, renameView, setDefaultView, type ViewErrorCode } from "./views/model";
import { MAX_VIEWS_PER_TABLE, type StoreProblem, type UserScope, type ViewScope, type ViewState, type ViewStore, type ViewsDocument } from "./views/types";
import type { ValidationContext } from "./views/validate";
import { ViewsMenu, type ViewActions } from "./views/ViewsMenu";

export interface ManagedDataTableProps<Row>
  extends Omit<DataTableProps<Row>, "columns" | "onQueryChange" | "defaultSort" | "defaultFilters" | "hiddenColumns" | "frozenOffsets" | "onColumnResize" | "className">,
    ExportProps {
  /** TOUTES les colonnes déclarées (affichées ou non). Tableau STABLE (constante ou `useMemo`). */
  readonly columns: readonly ManagedColumn<Row>[];
  /** Un identifiant par écran ; clé du stockage. */
  readonly tableId: string;
  /** Entreprise et utilisateur de la SESSION. `null` : rien n'est mémorisé, pas de vues nommées. */
  readonly scope: UserScope | null;
  readonly store?: ViewStore;
  readonly defaultSort?: QueryState["sort"];
  readonly defaultFilters?: QueryState["filters"];
  /**
   * Contrairement à `DataTable`, appelé UNE fois au démarrage (après la lecture du stockage, avec la vue par défaut
   * s'il y en a une), puis à chaque changement. L'écran attend cet appel pour sa PREMIÈRE requête : une seule requête.
   */
  readonly onQueryChange?: (change: QueryChange) => void;
  readonly maxViews?: number;
  readonly className?: string;
}

const NO_FIELDS: NonNullable<DataTableProps<never>["serverFields"]> = [];
const NO_SORT: readonly SortSpec[] = [];
const NO_FILTERS: readonly FilterSpec[] = [];

function newId(): string {
  const crypto = globalThis.crypto as Crypto | undefined;
  return typeof crypto?.randomUUID === "function" ? crypto.randomUUID() : `v${Date.now().toString(36)}${Math.random().toString(36).slice(2, 10)}`;
}

function useLanguage(): TableLanguage {
  const { i18n } = useTranslation();
  return isLanguage(i18n.language) ? i18n.language : DEFAULT_LANGUAGE;
}

function context<Row>(props: ManagedDataTableProps<Row>, language: TableLanguage): ValidationContext<Row> {
  return { columns: props.columns, mode: props.mode ?? "local", serverFields: props.serverFields ?? NO_FIELDS, language, ...(props.maxViews === undefined ? {} : { maxViews: props.maxViews }) };
}

/** Lit le stockage, calcule le point de départ, puis seulement monte la grille : aucune requête avant la vue par défaut. */
function Loader<Row>(props: ManagedDataTableProps<Row>) {
  const { scope, tableId } = props;
  const store = props.store ?? sessionViewStore;
  const language = useLanguage();
  const { t } = useTranslation();
  const defaults = { sort: props.defaultSort ?? NO_SORT, filters: props.defaultFilters ?? NO_FILTERS };
  const resolve = useStableCallback((layout: Parameters<typeof resolveBoot>[0], views: Parameters<typeof resolveBoot>[1]) =>
    resolveBoot(layout, views, context(props, language), defaults),
  );
  const [boot, setBoot] = useState<Boot | null>(() => (scope === null ? resolveBoot(null, null, context(props, language), defaults) : null));
  const entreprise = scope?.entreprise;
  const utilisateur = scope?.utilisateur;
  useEffect(() => {
    if (entreprise === undefined || utilisateur === undefined) return;
    let alive = true;
    const where: ViewScope = { entreprise, utilisateur, table: tableId };
    Promise.all([store.loadLayout(where), store.loadViews(where)]).then(
      ([layout, views]) => {
        if (alive) setBoot(resolve(layout, views));
      },
      () => {
        if (alive) setBoot(resolve({ data: undefined, problem: "unavailable" }, { data: undefined, problem: "unavailable" }));
      },
    );
    return () => {
      alive = false;
    };
  }, [store, entreprise, utilisateur, tableId, resolve]);
  if (boot === null) {
    return (
      <p role="status" className="text-t-corps text-texte-secondaire">
        {t("dataTable.views.loading")}
      </p>
    );
  }
  return <Ready {...props} store={store} boot={boot} language={language} />;
}

interface Announcement {
  readonly n: number;
  readonly text: string;
}

function Ready<Row>(props: ManagedDataTableProps<Row> & { readonly store: ViewStore; readonly boot: Boot; readonly language: TableLanguage }) {
  const { columns, tableId, scope, store, boot, language, className, maxViews = MAX_VIEWS_PER_TABLE, onQueryChange, onExport, exportFormats, exportName, ...grid } = props;
  const { t } = useTranslation();
  const mode: GridMode = grid.mode ?? "local";
  const serverFields = grid.serverFields ?? NO_FIELDS;

  const [layout, setLayout] = useState<ColumnLayout>(boot.layout);
  const [views, setViews] = useState<ViewsDocument>(boot.views);
  const [start, setStart] = useState({ key: 0, sort: boot.sort, filters: boot.filters });
  const [query, setQuery] = useState<QueryState>({ sort: boot.sort, filters: boot.filters });
  const [storage, setStorage] = useState<StoreProblem | null>(boot.storage);
  const [announcement, setAnnouncement] = useState<Announcement>({ n: 0, text: "" });
  const [exportError, setExportError] = useState<ExportErrorCode | null>(null);
  const queue = useRef<Promise<void>>(Promise.resolve());

  const entreprise = scope?.entreprise;
  const utilisateur = scope?.utilisateur;
  const where = useMemo<ViewScope | null>(
    () => (entreprise === undefined || utilisateur === undefined ? null : { entreprise, utilisateur, table: tableId }),
    [entreprise, utilisateur, tableId],
  );
  const announce = (text: string) => {
    setAnnouncement((previous) => ({ n: previous.n + 1, text }));
  };
  /** Les écritures partent dans l'ordre : la dernière gagne, jamais une ancienne par-dessus une récente. */
  const persist = (task: (target: ViewScope) => Promise<StoreProblem | null>) => {
    if (where === null) return;
    queue.current = queue.current
      .then(() => task(where))
      .then(
        (problem) => {
          setStorage(problem);
        },
        () => {
          setStorage("unavailable");
        },
      );
  };

  const emit = useStableCallback((state: QueryState) => {
    const built = buildQuery(mode, state, serverFields);
    onQueryChange?.({ ...state, params: built.ok ? built.value : mode === "server" ? [] : null });
  });
  const emitted = useRef(false);
  useEffect(() => {
    if (emitted.current) return;
    emitted.current = true;
    emit(query);
  }, [emit, query]);

  const plan = useMemo(() => planColumns(columns, layout), [columns, layout]);
  const displayedIds = useMemo(() => plan.displayed.map((column) => column.id), [plan]);
  const hidden = hiddenQuery(displayedIds, query);
  const headerOf = (id: string) => columns.find((column) => column.id === id)?.header ?? id;

  // --- colonnes -------------------------------------------------------------------------------------
  const commitLayout = (next: ColumnLayout, remember: boolean) => {
    setLayout(next);
    if (remember) persist((target) => store.saveLayout(target, next));
  };
  const onToggleHidden = (id: string) => {
    const next = toggleHidden(columns, layout, id);
    if (next === layout) return;
    commitLayout(next, true);
    const queried = query.filters.some((filter) => filter.columnId === id) || query.sort.some((term) => term.columnId === id);
    announce(isHidden(next, id) ? t(queried ? "dataTable.columns.hiddenWithQuery" : "dataTable.columns.hidden", { column: headerOf(id) }) : t("dataTable.columns.shown", { column: headerOf(id) }));
  };
  const onToggleFrozen = (id: string) => {
    const next = toggleFrozen(columns, layout, id);
    if (next === layout) return;
    commitLayout(next, true);
    announce(t(Object.hasOwn(next, id) && next[id]?.frozen === true ? "dataTable.columns.frozen" : "dataTable.columns.unfrozen", { column: headerOf(id) }));
  };
  const onReset = () => {
    commitLayout({}, true);
    announce(t("dataTable.columns.layoutReset"));
  };
  const onColumnResize = (change: ColumnResize) => {
    const next = setWidth(columns, layout, change.columnId, change.width);
    commitLayout(next, change.phase !== "move");
    if (change.phase === "reset") announce(t("dataTable.columns.widthReset", { column: headerOf(change.columnId) }));
    else if (change.phase !== "move") announce(t("dataTable.columns.width", { column: headerOf(change.columnId), width: Object.hasOwn(next, change.columnId) ? (next[change.columnId]?.width ?? "") : "" }));
  };

  // --- vues -----------------------------------------------------------------------------------------
  const current = (): ViewState => ({ layout, sort: query.sort, filters: query.filters });
  const commitViews = (next: ViewsDocument) => {
    setViews(next);
    persist((target) => store.saveViews(target, next));
  };
  const nameOf = (id: string) => findView(views, id)?.name ?? "";
  const actions: ViewActions = {
    apply: (id) => {
      const view = findView(views, id);
      if (view === undefined) return;
      const next = normalizeLayout(columns, view.layout);
      commitLayout(next, true);
      const state = { sort: view.sort, filters: view.filters };
      setQuery(state);
      setStart((previous) => ({ key: previous.key + 1, ...state }));
      emit(state);
      announce(t("dataTable.views.applied", { name: view.name }));
    },
    save: (name) => {
      const made = createView(views, name, current(), newId(), maxViews);
      if (!made.ok) return made.code;
      commitViews(made.value.document);
      announce(t("dataTable.views.saved", { name: made.value.view.name }));
      return null;
    },
    rename: (id, name): ViewErrorCode | null => {
      const done = renameView(views, id, name);
      if (!done.ok) return done.code;
      commitViews(done.value);
      announce(t("dataTable.views.renamed", { name: findView(done.value, id)?.name ?? name }));
      return null;
    },
    overwrite: (id) => {
      const done = overwriteView(views, id, current());
      if (!done.ok) return;
      commitViews(done.value);
      announce(t("dataTable.views.overwritten", { name: nameOf(id) }));
    },
    remove: (id) => {
      const name = nameOf(id);
      const done = deleteView(views, id);
      if (!done.ok) return;
      commitViews(done.value);
      announce(t("dataTable.views.deleted", { name }));
    },
    setDefault: (id) => {
      const done = setDefaultView(views, id);
      if (!done.ok) return;
      commitViews(done.value);
      announce(id === null ? t("dataTable.views.defaultCleared") : t("dataTable.views.defaultSet", { name: nameOf(id) }));
    },
  };

  // --- export ---------------------------------------------------------------------------------------
  const loadedRows = useMemo(() => {
    if (mode === "server") return grid.rows;
    const built = buildView(grid.rows, columns, query, mode, language);
    return built.rows;
  }, [grid.rows, columns, query, mode, language]);
  const onEvent = (event: ExportEvent) => {
    if (event.kind === "error") {
      setExportError(event.code);
      return;
    }
    setExportError(null);
    announce(event.kind === "cancelled" ? t("dataTable.export.cancelled") : event.rows === null ? t("dataTable.export.done", { file: event.file }) : t("dataTable.export.doneRows", { file: event.file, rows: event.rows }));
  };
  const exporter = useExport<Row>({
    onExport,
    name: exportName ?? tableId,
    columns: plan.displayed,
    sort: query.sort,
    filters: query.filters,
    getRows: () => loadedRows,
    language,
    decimalSeparator: grid.decimalSeparator,
    onEvent,
  });

  const queryStatus = hidden.filters.length > 0 || hidden.sort.length > 0 || query.filters.length > 0;
  return (
    <div className={cn("flex h-128 min-h-0 flex-col gap-2", className)}>
      <div role="group" aria-label={t("dataTable.columns.bar")} className="flex flex-wrap items-center gap-2">
        <ColumnsMenu columns={columns} layout={layout} onToggleHidden={onToggleHidden} onToggleFrozen={onToggleFrozen} onReset={onReset} />
        {where !== null && <ViewsMenu list={views} max={maxViews} retention={store.retention} actions={actions} />}
        <ExportMenu
          rows={loadedRows.length}
          local={mode === "local"}
          serverFormats={onExport === undefined ? [] : (exportFormats ?? [])}
          running={exporter.running}
          onChoose={(format, scope) => {
            setExportError(null);
            void exporter.start(format, scope);
          }}
          onCancel={exporter.cancel}
        />
        {exporter.running && <span role="status" className="text-t-legende text-texte-secondaire">{t("dataTable.export.running")}</span>}
        {queryStatus && (
          <p className="flex flex-wrap gap-x-2 text-t-legende text-texte-secondaire">
            {query.filters.length > 0 && <span>{t("dataTable.columns.filtersActive", { total: query.filters.length })}</span>}
            {hidden.filters.length > 0 && <span>{t("dataTable.columns.filtersHidden", { hidden: hidden.filters.length })}</span>}
            {hidden.sort.length > 0 && <span>{t("dataTable.columns.sortHidden", { columns: hidden.sort.map((term) => headerOf(term.columnId)).join(", ") })}</span>}
          </p>
        )}
      </div>
      {exportError !== null && (
        <p role="alert" className="text-t-corps text-titre">
          {t(`dataTable.errors.${exportError}`)}
        </p>
      )}
      {storage !== null && <p role="status" className="text-t-legende text-texte-secondaire">{t(`dataTable.views.storage.${storage}`)}</p>}
      {boot.dropped > 0 && <p role="status" className="text-t-legende text-texte-secondaire">{t("dataTable.views.issues", { total: boot.dropped })}</p>}
      <div role="status" aria-live="polite" className="sr-only">
        <span key={announcement.n}>{announcement.text}</span>
      </div>
      <DataTable
        key={start.key}
        {...grid}
        columns={plan.displayed}
        hiddenColumns={plan.hidden}
        frozenOffsets={plan.frozenOffsets}
        onColumnResize={onColumnResize}
        defaultSort={start.sort}
        defaultFilters={start.filters}
        onQueryChange={(change) => {
          setQuery({ sort: change.sort, filters: change.filters });
          onQueryChange?.(change);
        }}
        className="h-auto flex-1"
      />
    </div>
  );
}

/**
 * Tableau complet (E7d) : `DataTable` + colonnes (masquer, figer, redimensionner), vues enregistrées et export.
 * La clé remet tout l'état à zéro quand l'entreprise, l'utilisateur ou la table change : aucun état d'une autre session.
 */
export function ManagedDataTable<Row>(props: ManagedDataTableProps<Row>) {
  const key = props.scope === null ? `-|${props.tableId}` : `${encodeURIComponent(props.scope.entreprise)}|${encodeURIComponent(props.scope.utilisateur)}|${props.tableId}`;
  return <Loader key={key} {...props} />;
}
