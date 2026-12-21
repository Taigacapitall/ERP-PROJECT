// Point de départ de la table (E7d) : mise en page, vues et requête initiales, calculées UNE fois après la lecture
// du stockage et AVANT la première requête. Pur : les lectures arrivent en paramètres.
import type { FilterSpec, SortSpec } from "../core";
import type { ColumnLayout } from "../columns/types";

import { defaultView } from "./model";
import { validateLayout, validateQuery, validateViews, totalIssues, type ValidationContext } from "./validate";
import { EMPTY_VIEWS, type Loaded, type StoreProblem, type ViewsDocument } from "./types";

export interface Boot {
  readonly layout: ColumnLayout;
  readonly views: ViewsDocument;
  readonly sort: readonly SortSpec[];
  readonly filters: readonly FilterSpec[];
  /** Vue par défaut appliquée au départ, s'il y en a une. */
  readonly appliedViewId: string | null;
  /** Premier incident de stockage rencontré. */
  readonly storage: StoreProblem | null;
  /** Éléments de vues ou de mise en page écartés à la lecture. */
  readonly dropped: number;
}

export interface Defaults {
  readonly sort: readonly SortSpec[];
  readonly filters: readonly FilterSpec[];
}

/**
 * La vue par défaut, si elle existe, l'emporte sur la mise en page mémorisée et sur les réglages de l'écran : c'est
 * exactement ce que ferait « appliquer cette vue ». Sans elle : mise en page mémorisée, puis réglages de l'écran
 * (relus par les mêmes validateurs).
 */
export function resolveBoot<Row>(layout: Loaded | null, views: Loaded | null, context: ValidationContext<Row>, defaults: Defaults): Boot {
  const checkedLayout = validateLayout(layout?.data, context.columns);
  const checkedViews = views === null ? { value: EMPTY_VIEWS, issues: {} } : validateViews(views.data, context);
  const chosen = defaultView(checkedViews.value);
  const fallback = validateQuery(defaults.sort, defaults.filters, context);
  return {
    layout: chosen?.layout ?? checkedLayout.value,
    views: checkedViews.value,
    sort: chosen?.sort ?? fallback.value.sort,
    filters: chosen?.filters ?? fallback.value.filters,
    appliedViewId: chosen?.id ?? null,
    storage: layout?.problem ?? views?.problem ?? null,
    dropped: totalIssues(checkedLayout.issues) + totalIssues(checkedViews.issues),
  };
}
