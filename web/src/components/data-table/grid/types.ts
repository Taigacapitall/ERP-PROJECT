// API publique de la grille (E7b). Le noyau d'E7a (`../core`) fait tout le calcul ; la grille l'affiche.
import type { ReactNode } from "react";

import type { EditProps } from "../edit/types";
import type {
  CellValue,
  ColumnDef,
  FilterSpec,
  QueryParams,
  ServerField,
  SortSpec,
  TableLanguage,
} from "../core";

/** Ce que reçoit le rendu personnalisé d'une cellule (`GridColumn.cell`). Lecture seule. */
export interface CellContext<Row> {
  readonly row: Row;
  readonly rowIndex: number;
  readonly column: GridColumn<Row>;
  readonly value: CellValue;
  /** Texte formaté par la grille (montant, date, libellé d'option) : à réutiliser tel quel. */
  readonly text: string;
  readonly language: TableLanguage;
}

export interface GridColumn<Row> extends ColumnDef<Row> {
  /** Point d'extension d'E4 : remplace le contenu de la cellule, jamais son rôle ni son clavier. */
  readonly cell?: (context: CellContext<Row>) => ReactNode;
  /** Faux : la colonne n'a ni entonnoir ni panneau de filtre. Vrai par défaut. */
  readonly filterable?: boolean;
  /**
   * E7c : vrai = Suppr / Retour arrière / texte vide peuvent EFFACER la cellule. Faux par défaut : l'API clients
   * ne sait pas effacer un champ, l'effacement est refusé avec `not_clearable`.
   */
  readonly clearable?: boolean;
}

/** `local` : la grille trie et filtre. `server` : elle ne fait que demander (`onQueryChange`). */
export type GridMode = "local" | "server";

export interface QueryState {
  readonly sort: readonly SortSpec[];
  readonly filters: readonly FilterSpec[];
}

export interface QueryChange extends QueryState {
  /** Paramètres D3 produits par `toListQuery` ; `null` en mode local. */
  readonly params: QueryParams | null;
}

/** `row` : -1 = ligne d'en-têtes. `column` : -1 = case de sélection, sinon index dans `columns`. */
export interface GridPosition {
  readonly row: number;
  readonly column: number;
}

/** E7d : demande de largeur pour une colonne. `width: null` = retour à la largeur déclarée (double clic sur la poignée). */
export interface ColumnResize {
  readonly columnId: string;
  readonly width: number | null;
  /** `move` : en cours de glissement ; `end` : fin du glissement ; `key` : un pas au clavier ; `reset` : retour au défaut. */
  readonly phase: "move" | "end" | "key" | "reset";
}

export interface DataTableProps<Row> extends EditProps<Row> {
  /** Nom accessible de la grille. */
  readonly label: string;
  readonly columns: readonly GridColumn<Row>[];
  readonly rows: readonly Row[];
  readonly getRowId: (row: Row) => string;
  readonly mode?: GridMode;
  /** Mode serveur : `columnId` = nom du champ. Une colonne absente n'est ni triable ni filtrable. */
  readonly serverFields?: readonly ServerField[];
  readonly defaultSort?: readonly SortSpec[];
  readonly defaultFilters?: readonly FilterSpec[];
  /** Appelé quand l'utilisateur change le tri ou les filtres (jamais au montage). */
  readonly onQueryChange?: (change: QueryChange) => void;
  readonly loading?: boolean;
  /** Mode serveur : une page suivante existe. */
  readonly hasMore?: boolean;
  /** Total connu (D3 n'en donne pas : à omettre le plus souvent). */
  readonly totalCount?: number;
  /** Curseur de la page suivante, utilisé seulement pour ne demander qu'une fois par curseur. */
  readonly cursor?: string | null;
  readonly onLoadMore?: () => void;
  /**
   * E7d : colonnes retirées de l'affichage dont le tri et les filtres RESTENT actifs (le tableau `columns` ne contient
   * que les colonnes AFFICHÉES). Elles ne servent qu'au calcul local et à l'affichage des filtres actifs.
   */
  readonly hiddenColumns?: readonly GridColumn<Row>[];
  /** E7d : décalage gauche (px) des premières colonnes de `columns`, figées ; la case de sélection n'est pas comptée. */
  readonly frozenOffsets?: readonly number[];
  /** E7d : sa présence active les poignées de redimensionnement et Ctrl + Maj + flèches sur un en-tête. */
  readonly onColumnResize?: (change: ColumnResize) => void;
  readonly selectable?: boolean;
  readonly selection?: ReadonlySet<string>;
  readonly onSelectionChange?: (selection: ReadonlySet<string>) => void;
  readonly onActiveCellChange?: (position: GridPosition) => void;
  /** Taille supposée avant la première mesure (tests, rendu initial). */
  readonly initialViewport?: { readonly height: number; readonly width: number };
  readonly className?: string;
}
