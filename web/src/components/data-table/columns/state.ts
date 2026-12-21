// État des colonnes (E7d) : fonctions pures, sans React ni DOM. Une seule source de règles pour les bornes,
// le masquage et le figement ; l'interface et le stockage ne font qu'appeler ces fonctions.
import type { ColumnLayout, ColumnPlan, ColumnSetting } from "./types";

/** Bornes de largeur (décision E7d : 60 px au minimum, 600 px au maximum). */
export const MIN_RESIZE_WIDTH = 60;
export const MAX_RESIZE_WIDTH = 600;
/** Au plus ce nombre de colonnes figées (E7d-7). */
export const MAX_FROZEN_COLUMNS = 3;
/** Pas du redimensionnement au clavier. */
export const RESIZE_STEP = 16;
/** Largeur d'une colonne figée sans largeur déclarée : un décalage exige une largeur connue. */
export const DEFAULT_FROZEN_WIDTH = 160;

/** Ce que l'état exige d'une colonne déclarée. */
export interface ColumnLike {
  readonly id: string;
  readonly width?: number;
  readonly hideable?: boolean;
}

export const EMPTY_LAYOUT: ColumnLayout = Object.freeze({});

/** Largeur entière dans les bornes. */
export function clampWidth(width: number): number {
  const whole = Number.isFinite(width) ? Math.round(width) : MIN_RESIZE_WIDTH;
  return Math.min(MAX_RESIZE_WIDTH, Math.max(MIN_RESIZE_WIDTH, whole));
}

const isHideable = (column: ColumnLike) => column.hideable !== false;

function compact(setting: ColumnSetting): ColumnSetting | null {
  const next: { width?: number; hidden?: true; frozen?: true } = {};
  if (setting.width !== undefined) next.width = setting.width;
  if (setting.hidden === true) next.hidden = true;
  if (setting.frozen === true) next.frozen = true;
  return Object.keys(next).length === 0 ? null : next;
}

/**
 * Ramène une mise en page quelconque à une mise en page VALIDE pour ces colonnes : colonnes inconnues retirées,
 * largeurs bornées, colonne non masquable jamais masquée, au moins une colonne visible, une colonne masquée
 * jamais figée, au plus `MAX_FROZEN_COLUMNS` colonnes figées (les premières dans l'ordre de déclaration).
 * Idempotente. Rend la MÊME référence si rien ne change.
 */
export function normalizeLayout(columns: readonly ColumnLike[], layout: ColumnLayout): ColumnLayout {
  const entries: [string, ColumnSetting][] = [];
  for (const column of columns) {
    const raw = Object.hasOwn(layout, column.id) ? layout[column.id] : undefined;
    if (raw === undefined) continue;
    const width = raw.width === undefined ? undefined : clampWidth(raw.width);
    const hidden = raw.hidden === true && isHideable(column);
    const setting = compact({ ...(width === undefined ? {} : { width }), hidden, frozen: raw.frozen === true && !hidden });
    if (setting !== null) entries.push([column.id, setting]);
  }
  const visible = columns.filter((column) => !entries.some(([id, setting]) => id === column.id && setting.hidden === true));
  if (visible.length === 0) {
    // Tout masqué : on réaffiche la première colonne.
    const first = columns[0];
    if (first !== undefined) {
      const at = entries.findIndex(([id]) => id === first.id);
      const current = at === -1 ? undefined : entries[at];
      const shown = compact({ ...(current?.[1].width === undefined ? {} : { width: current[1].width }), frozen: false });
      if (at !== -1) entries.splice(at, 1);
      if (shown !== null) entries.push([first.id, shown]);
    }
  }
  let frozen = 0;
  const limited = entries.flatMap(([id, setting]): [string, ColumnSetting][] => {
    if (setting.frozen !== true) return [[id, setting]];
    frozen += 1;
    if (frozen <= MAX_FROZEN_COLUMNS) return [[id, setting]];
    const trimmed = compact({ ...(setting.width === undefined ? {} : { width: setting.width }) });
    return trimmed === null ? [] : [[id, trimmed]];
  });
  const next: ColumnLayout = Object.fromEntries(limited);
  return sameLayout(next, layout) ? layout : next;
}

function sameSetting(a: ColumnSetting | undefined, b: ColumnSetting | undefined): boolean {
  return a?.width === b?.width && (a?.hidden ?? false) === (b?.hidden ?? false) && (a?.frozen ?? false) === (b?.frozen ?? false);
}

export function sameLayout(a: ColumnLayout, b: ColumnLayout): boolean {
  const keys = new Set([...Object.keys(a), ...Object.keys(b)]);
  for (const key of keys) {
    if (!sameSetting(Object.hasOwn(a, key) ? a[key] : undefined, Object.hasOwn(b, key) ? b[key] : undefined)) return false;
  }
  return true;
}

function withSetting(columns: readonly ColumnLike[], layout: ColumnLayout, id: string, patch: ColumnSetting): ColumnLayout {
  if (!columns.some((column) => column.id === id)) return layout;
  const current = Object.hasOwn(layout, id) ? layout[id] : undefined;
  const merged = compact({ ...current, ...patch });
  const rest = Object.fromEntries(Object.entries(layout).filter(([key]) => key !== id));
  return normalizeLayout(columns, merged === null ? rest : { ...rest, [id]: merged });
}

/** `null` : retour à la largeur déclarée. */
export function setWidth(columns: readonly ColumnLike[], layout: ColumnLayout, id: string, width: number | null): ColumnLayout {
  return withSetting(columns, layout, id, { width: width === null ? undefined : clampWidth(width) });
}

export const isHidden = (layout: ColumnLayout, id: string): boolean => Object.hasOwn(layout, id) && layout[id]?.hidden === true;
export const isFrozen = (layout: ColumnLayout, id: string): boolean => Object.hasOwn(layout, id) && layout[id]?.frozen === true;

/** Peut-on masquer cette colonne ? Non si elle n'est pas masquable ou si c'est la dernière visible. */
export function canHide(columns: readonly ColumnLike[], layout: ColumnLayout, id: string): boolean {
  const column = columns.find((candidate) => candidate.id === id);
  if (column === undefined || !isHideable(column) || isHidden(layout, id)) return false;
  return columns.some((other) => other.id !== id && !isHidden(layout, other.id));
}

/** Masque ou affiche. Refus (dernière colonne visible, colonne non masquable) : la mise en page revient inchangée. */
export function toggleHidden(columns: readonly ColumnLike[], layout: ColumnLayout, id: string): ColumnLayout {
  if (isHidden(layout, id)) return withSetting(columns, layout, id, { hidden: false });
  return canHide(columns, layout, id) ? withSetting(columns, layout, id, { hidden: true, frozen: false }) : layout;
}

export function frozenCount(columns: readonly ColumnLike[], layout: ColumnLayout): number {
  return columns.filter((column) => isFrozen(layout, column.id) && !isHidden(layout, column.id)).length;
}

/** Peut-on figer cette colonne (visible, pas déjà figée, limite non atteinte) ? */
export function canFreeze(columns: readonly ColumnLike[], layout: ColumnLayout, id: string): boolean {
  return columns.some((column) => column.id === id) && !isHidden(layout, id) && !isFrozen(layout, id) && frozenCount(columns, layout) < MAX_FROZEN_COLUMNS;
}

/** Fige ou libère. Refus (limite atteinte, colonne masquée) : la mise en page revient inchangée. */
export function toggleFrozen(columns: readonly ColumnLike[], layout: ColumnLayout, id: string): ColumnLayout {
  if (isFrozen(layout, id)) return withSetting(columns, layout, id, { frozen: false });
  return canFreeze(columns, layout, id) ? withSetting(columns, layout, id, { frozen: true }) : layout;
}

/** Tableau des colonnes affichées (figées d'abord, masquées retirées) et décalages de figement. Ne modifie pas l'entrée. */
export function planColumns<Column extends ColumnLike>(columns: readonly Column[], layout: ColumnLayout): ColumnPlan<Column> {
  const safe = normalizeLayout(columns, layout);
  const visible = columns.filter((column) => !isHidden(safe, column.id));
  const hidden = columns.filter((column) => isHidden(safe, column.id));
  const frozenColumns = visible.filter((column) => isFrozen(safe, column.id));
  const others = visible.filter((column) => !isFrozen(safe, column.id));
  const sized = (column: Column): Column => {
    const width = Object.hasOwn(safe, column.id) ? safe[column.id]?.width : undefined;
    return width === undefined ? column : { ...column, width };
  };
  const frozenSized = frozenColumns.map((column) => {
    const next = sized(column);
    return next.width === undefined ? { ...next, width: DEFAULT_FROZEN_WIDTH } : next;
  });
  const offsets: number[] = [];
  let total = 0;
  for (const column of frozenSized) {
    offsets.push(total);
    total += column.width ?? DEFAULT_FROZEN_WIDTH;
  }
  return { displayed: [...frozenSized, ...others.map(sized)], hidden, frozenOffsets: offsets };
}

export const isDefaultLayout = (layout: ColumnLayout): boolean => Object.keys(layout).length === 0;
