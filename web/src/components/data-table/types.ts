// Types du tableau de données (E7a). Aucune valeur d'exécution : voir `core/`.

export type TableLanguage = "fr" | "en";

/** Séparateur décimal des montants copiés : un paramètre du sérialiseur, pas une propriété de la langue. */
export type DecimalSeparator = "," | ".";

export type ColumnType = "text" | "amount" | "date" | "enum";

export interface ColumnOption {
  readonly value: string;
  readonly label: string;
}

export interface ColumnDef<Row> {
  readonly id: string;
  /** Texte déjà traduit, fourni par l'écran. */
  readonly header: string;
  readonly type: ColumnType;
  /** Valeur brute : texte, décimal canonique, date ISO ou valeur d'option. */
  readonly accessor: (row: Row) => string | null | undefined;
  /** Devise ISO 4217 de la ligne (colonnes `amount`). */
  readonly currency?: (row: Row) => string | null | undefined;
  /** Faux par défaut. */
  readonly totalizable?: boolean;
  /** Faux par défaut. */
  readonly editable?: boolean;
  /** Vrai par défaut. */
  readonly sortable?: boolean;
  readonly options?: readonly ColumnOption[];
  readonly width?: number;
}

export type ErrorCode =
  | "invalid_decimal"
  | "ambiguous_decimal"
  | "decimal_too_long"
  | "currency_mismatch"
  | "missing_currency"
  | "invalid_date"
  | "two_digit_year"
  | "unknown_option"
  | "unknown_column"
  | "operator_not_allowed"
  | "invalid_filter_value"
  | "not_sortable"
  | "read_only_cell"
  | "out_of_bounds"
  | "paste_too_large"
  | "unterminated_quote"
  | "too_many_sorts"
  | "duplicate_sort"
  | "too_many_filters"
  | "duplicate_filter"
  | "field_not_allowed"
  | "local_operator"
  | "value_too_long"
  | "comma_in_list_value"
  | "too_many_list_values";

export interface Failure {
  readonly ok: false;
  readonly code: ErrorCode;
}

export type Result<T> = { readonly ok: true; readonly value: T } | Failure;

/** Décimal exact : `units` × 10^-`scale`. */
export interface Decimal {
  readonly units: bigint;
  readonly scale: number;
}

export type CellValue =
  | { readonly kind: "empty" }
  | { readonly kind: "text"; readonly value: string }
  | { readonly kind: "amount"; readonly value: string; readonly currency: string | null }
  | { readonly kind: "date"; readonly value: string }
  | { readonly kind: "enum"; readonly value: string }
  | { readonly kind: "invalid"; readonly raw: string; readonly code: ErrorCode };

export interface SortSpec {
  readonly columnId: string;
  readonly direction: "asc" | "desc";
}

/** Opérateurs du contrat D3. */
export type ServerFilterOp =
  | "eq"
  | "ne"
  | "in"
  | "contains"
  | "startswith"
  | "gt"
  | "gte"
  | "lt"
  | "lte";

/** Les trois derniers sont locaux : jamais envoyés au serveur. */
export type FilterOp = ServerFilterOp | "between" | "empty" | "notempty";

/** Sérialisable en JSON. `value` : liste pour `in` et `between`, `null` pour `empty` et `notempty`. */
export interface FilterSpec {
  readonly columnId: string;
  readonly op: FilterOp;
  readonly value: string | readonly string[] | null;
}

export interface Total {
  readonly columnId: string;
  readonly currency: string | null;
  readonly total: string;
  /** Lignes additionnées. */
  readonly rowCount: number;
  /** Cellules illisibles, exclues de la somme : à signaler à l'écran. */
  readonly invalidCount: number;
}

export interface TsvLimits {
  readonly maxCells: number;
  readonly maxBytes: number;
}

export interface CellPosition {
  readonly row: number;
  readonly column: number;
}

export interface PasteOptions<Row> {
  /** Lignes visibles, dans l'ordre affiché. */
  readonly rows: readonly Row[];
  /** Colonnes visibles, dans l'ordre affiché. */
  readonly columns: readonly ColumnDef<Row>[];
  readonly language: TableLanguage;
  readonly anchor: CellPosition;
  readonly limits?: TsvLimits;
}

export interface PasteCell extends CellPosition {
  readonly columnId: string | null;
  readonly input: string;
  readonly result: Result<CellValue>;
}

export interface PastePlan {
  readonly cells: readonly PasteCell[];
}

/** Champ interrogeable du serveur : même forme que `FieldInfo` du port D3. */
export interface ServerField {
  readonly name: string;
  readonly kind: "id" | "string" | "enum" | "date" | "datetime" | "bool";
  readonly ops: readonly FilterOp[];
  readonly sortable: boolean;
  readonly choices?: readonly string[];
}
