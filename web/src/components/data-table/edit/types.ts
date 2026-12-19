// API publique de l'édition et du collage (E7c). Le composant n'appelle jamais l'API : il valide la FORME,
// remet les changements à l'écran (`onCommit`) et affiche ce que l'écran répond. Le serveur décide (R4).
import type { ErrorCode } from "../core";

/** Codes de forme du noyau (E7a) plus ceux d'E7c. Chacun a sa clé `dataTable.errors.<code>` en FR et en EN. */
export type EditCode = ErrorCode | "not_clearable" | "paste_out_of_range";

/** Changements d'UNE ligne, valeurs canoniques : texte, décimal, date ISO, valeur d'option ; `null` = effacer. */
export interface RowChange {
  readonly rowId: string;
  /** Version lue de la ligne (`getRowVersion`) : l'écran en fait son `If-Match`. `null` si non fournie. */
  readonly version: string | null;
  readonly values: Readonly<Record<string, string | null>>;
}

/** Réponse de l'écran pour une ligne. `rejected.message` est DÉJÀ traduit par l'écran (règle serveur, 422). */
export type RowOutcome =
  | { readonly rowId: string; readonly status: "ok" }
  /** 412 : la ligne a été modifiée ailleurs. Jamais d'écrasement silencieux. */
  | { readonly rowId: string; readonly status: "stale" }
  | { readonly rowId: string; readonly status: "rejected"; readonly message: string; readonly columnId?: string }
  | { readonly rowId: string; readonly status: "network" };

/** Une réponse par ligne envoyée. Une ligne absente de la réponse est traitée comme « résultat inconnu ». */
export type CommitOutcome = readonly RowOutcome[];

/**
 * Appelé avec les changements regroupés par ligne. L'écran fait ses appels (un PATCH par ressource, sans
 * transaction globale) et renvoie le résultat par ligne. Pour que la valeur apparaisse, l'écran met aussi `rows`
 * à jour AVANT de résoudre la promesse (E7c-1, écriture pessimiste). Rejeter la promesse = échec réseau.
 */
export type CommitHandler = (changes: readonly RowChange[], signal: AbortSignal) => Promise<CommitOutcome>;

/** Réglages d'édition et de collage de `DataTable` (tous optionnels ; sans `onCommit`, la grille reste en lecture). */
export interface EditProps<Row> {
  readonly onCommit?: CommitHandler;
  /** Hors ligne, ou tout autre motif : l'édition, le collage et l'effacement sont refusés (E7c-9). */
  readonly editingDisabled?: boolean;
  /** Version courante d'une ligne, pour `RowChange.version`. */
  readonly getRowVersion?: (row: Row) => string | null;
  /** Au-delà de ce nombre de cellules À MODIFIER, le collage demande confirmation (E7c-4). */
  readonly confirmPasteAbove?: number;
  /**
   * Sélection de plage, copie et (avec `onCommit`) collage. Par défaut : vrai si `onCommit` est fourni.
   * Ctrl+A sur une cellule de données sélectionne alors la plage ; sur l'en-tête ou la case, il coche les lignes.
   */
  readonly cellSelection?: boolean;
  /** Séparateur décimal de la COPIE (E7a-2) ; absent, il suit la langue. La saisie reste liée à la langue. */
  readonly decimalSeparator?: "," | ".";
}

/** Seuil par défaut de confirmation (E7c-4). */
export const DEFAULT_PASTE_CONFIRM_ABOVE = 20;

/** Au plus ce nombre de lignes de détail est affiché sous la grille ; le total reste annoncé en clair. */
export const MAX_DETAIL_LINES = 50;
