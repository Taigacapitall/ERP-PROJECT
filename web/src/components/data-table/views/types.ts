// Vues enregistrées et stockage (E7d). Types et constantes seulement.
import type { FilterSpec, SortSpec } from "../core";
import type { ColumnLayout } from "../columns/types";

/** Version du schéma stocké. Une version inconnue n'est jamais lue « au mieux » : le document est écarté et signalé. */
export const VIEW_SCHEMA_VERSION = 1;
/** Plafonds : un seul endroit pour les changer. */
export const MAX_VIEWS_PER_TABLE = 20;
export const MAX_VIEW_NAME_LENGTH = 60;
/** Taille maximale d'un document lu ou écrit (octets UTF-8) : au-delà, on ne l'analyse pas. */
export const MAX_STORED_BYTES = 256 * 1024;
/** Longueur maximale d'une chaîne d'un filtre venant du stockage. */
export const MAX_STORED_STRING = 500;

/** Qui, où : tous trois viennent de la SESSION (R5), jamais d'une saisie. */
export interface UserScope {
  readonly entreprise: string;
  readonly utilisateur: string;
}
export interface ViewScope extends UserScope {
  /** Identifiant de la table (un par écran). */
  readonly table: string;
}

/** Ce qu'une vue mémorise. `layout` : largeurs, colonnes masquées et figées. */
export interface ViewState {
  readonly layout: ColumnLayout;
  readonly sort: readonly SortSpec[];
  readonly filters: readonly FilterSpec[];
}

export interface SavedView extends ViewState {
  readonly id: string;
  readonly name: string;
}

export interface ViewsDocument {
  readonly views: readonly SavedView[];
  /** Vue appliquée avant la première requête ; `null` si aucune. */
  readonly defaultId: string | null;
}

export const EMPTY_VIEWS: ViewsDocument = Object.freeze({ views: [], defaultId: null });

/**
 * `session` : les vues nommées (qui contiennent des valeurs de filtres) ne survivent pas à la session (défaut, E7d-5).
 * `persistante` : réservé aux appareils de confiance, à décider plus tard.
 */
export type Retention = "session" | "persistante";

/** Incident de stockage. Jamais bloquant : la table reste utilisable, l'état est annoncé. */
export type StoreProblem = "unavailable" | "unreadable" | "unknown_version" | "too_large" | "quota";

/** Une lecture : `data` est NON FIABLE (JSON quelconque ou `undefined` si rien n'est stocké). */
export interface Loaded {
  readonly data: unknown;
  readonly problem: StoreProblem | null;
}

/**
 * Stockage des mises en page et des vues. Asynchrone pour que le local (aujourd'hui) puisse être remplacé par le
 * serveur ou `offline-core` (plus tard) sans toucher à l'interface. Les lectures renvoient des données non fiables :
 * le consommateur les valide TOUJOURS (`views/validate.ts`), quel que soit le stockage.
 */
export interface ViewStore {
  readonly retention: Retention;
  /** Mise en page automatique (a) : persistante, aucune valeur métier. */
  loadLayout(scope: ViewScope): Promise<Loaded>;
  saveLayout(scope: ViewScope, layout: ColumnLayout): Promise<StoreProblem | null>;
  /** Vues nommées (b) : peuvent contenir des noms de clients et des montants. */
  loadViews(scope: ViewScope): Promise<Loaded>;
  saveViews(scope: ViewScope, document: ViewsDocument): Promise<StoreProblem | null>;
  /** Supprime TOUTES les vues nommées de cet utilisateur dans cette entreprise (déconnexion). Les mises en page restent. */
  clear(who: UserScope): Promise<void>;
}

/** Ce qui a été écarté à la lecture, pour le signaler sans détailler. */
export type ValidationIssue =
  | "document_invalid"
  | "version_unknown"
  | "view_invalid"
  | "view_duplicate"
  | "view_limit"
  | "column_unknown"
  | "sort_invalid"
  | "filter_invalid"
  | "setting_invalid";

export interface Validated<T> {
  readonly value: T;
  /** Nombre d'éléments écartés par type d'incident. Vide : tout était valide. */
  readonly issues: Readonly<Partial<Record<ValidationIssue, number>>>;
}
