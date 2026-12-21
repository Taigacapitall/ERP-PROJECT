// Opérations sur la liste des vues (E7d) : pures, sans stockage ni DOM. Chaque règle (nom, plafond, défaut) est ici.
import { EMPTY_VIEWS, MAX_VIEWS_PER_TABLE, MAX_VIEW_NAME_LENGTH, type SavedView, type ViewState, type ViewsDocument } from "./types";

export type ViewErrorCode = "view_empty_name" | "view_name_too_long" | "view_invalid_name" | "view_duplicate_name" | "view_too_many" | "view_unknown";

export type ViewResult<T> = { readonly ok: true; readonly value: T } | { readonly ok: false; readonly code: ViewErrorCode };

const fail = (code: ViewErrorCode): ViewResult<never> => ({ ok: false, code });
// Caractères de contrôle et séparateurs de ligne : refusés dans un nom (affiché dans des menus et annoncé à voix).
const FORBIDDEN = /[\p{Cc}\p{Zl}\p{Zp}]/u;

/** Nom nettoyé (NFC, espaces rognés et réduits), ou le code du refus. */
export function cleanName(input: string): ViewResult<string> {
  if (FORBIDDEN.test(input)) return fail("view_invalid_name");
  const name = input.normalize().replace(/\s+/gu, " ").trim();
  if (name === "") return fail("view_empty_name");
  if (Array.from(name).length > MAX_VIEW_NAME_LENGTH) return fail("view_name_too_long");
  return { ok: true, value: name };
}

/** Même nom si l'on ignore la casse et les accents. */
export const sameName = (a: string, b: string): boolean => a.localeCompare(b, undefined, { sensitivity: "base" }) === 0;

const taken = (list: ViewsDocument, name: string, except: string | null) =>
  list.views.some((view) => view.id !== except && sameName(view.name, name));

export function findView(list: ViewsDocument, id: string): SavedView | undefined {
  return list.views.find((view) => view.id === id);
}

export function createView(list: ViewsDocument, name: string, state: ViewState, id: string, max = MAX_VIEWS_PER_TABLE): ViewResult<{ readonly document: ViewsDocument; readonly view: SavedView }> {
  const cleaned = cleanName(name);
  if (!cleaned.ok) return cleaned;
  if (list.views.length >= max) return fail("view_too_many");
  if (taken(list, cleaned.value, null)) return fail("view_duplicate_name");
  const view: SavedView = { ...state, id, name: cleaned.value };
  return { ok: true, value: { document: { ...list, views: [...list.views, view] }, view } };
}

export function renameView(list: ViewsDocument, id: string, name: string): ViewResult<ViewsDocument> {
  const current = findView(list, id);
  if (current === undefined) return fail("view_unknown");
  const cleaned = cleanName(name);
  if (!cleaned.ok) return cleaned;
  if (taken(list, cleaned.value, id)) return fail("view_duplicate_name");
  return { ok: true, value: { ...list, views: list.views.map((view) => (view.id === id ? { ...view, name: cleaned.value } : view)) } };
}

/** Remplace l'état d'une vue (colonnes, tri, filtres) en gardant son nom et son identifiant. */
export function overwriteView(list: ViewsDocument, id: string, state: ViewState): ViewResult<ViewsDocument> {
  if (findView(list, id) === undefined) return fail("view_unknown");
  return { ok: true, value: { ...list, views: list.views.map((view) => (view.id === id ? { ...state, id: view.id, name: view.name } : view)) } };
}

/** Supprime la vue ; si c'était la vue par défaut, il n'y en a plus. */
export function deleteView(list: ViewsDocument, id: string): ViewResult<ViewsDocument> {
  if (findView(list, id) === undefined) return fail("view_unknown");
  return { ok: true, value: { views: list.views.filter((view) => view.id !== id), defaultId: list.defaultId === id ? null : list.defaultId } };
}

/** `null` : plus de vue par défaut. */
export function setDefaultView(list: ViewsDocument, id: string | null): ViewResult<ViewsDocument> {
  if (id !== null && findView(list, id) === undefined) return fail("view_unknown");
  return { ok: true, value: { ...list, defaultId: id } };
}

export function defaultView(list: ViewsDocument): SavedView | undefined {
  return list.defaultId === null ? undefined : findView(list, list.defaultId);
}

export const emptyViews = (): ViewsDocument => EMPTY_VIEWS;
