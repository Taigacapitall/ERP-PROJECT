// Types des colonnes gérées (E7d). Aucune valeur d'exécution.
import type { GridColumn } from "../grid/types";

/** Réglage d'UNE colonne. Absent = valeur par défaut de la déclaration. Aucune valeur métier. */
export interface ColumnSetting {
  /** Largeur en pixels (entier, bornée par `MIN_RESIZE_WIDTH` et `MAX_RESIZE_WIDTH`). */
  readonly width?: number;
  readonly hidden?: boolean;
  readonly frozen?: boolean;
}

/** Mise en page des colonnes, par identifiant de colonne. Sérialisable en JSON. */
export type ColumnLayout = Readonly<Record<string, ColumnSetting>>;

/** Colonne déclarée par l'écran. `hideable: false` : la colonne ne peut pas être masquée (identifiant de ligne). */
export interface ManagedColumn<Row> extends GridColumn<Row> {
  /** Vrai par défaut. */
  readonly hideable?: boolean;
}

/** Ce que la planification renvoie : le tableau des colonnes AFFICHÉES et ce qu'il faut pour les figer. */
export interface ColumnPlan<Column> {
  /** Colonnes affichées : figées d'abord, puis les autres, chacune dans l'ordre de déclaration. */
  readonly displayed: readonly Column[];
  /** Colonnes retirées de l'affichage, dans l'ordre de déclaration. */
  readonly hidden: readonly Column[];
  /** Décalage gauche (px) de chaque colonne figée, la case de sélection non comprise. Longueur = nombre de colonnes figées. */
  readonly frozenOffsets: readonly number[];
}
