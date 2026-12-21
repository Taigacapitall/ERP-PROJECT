// API publique de l'export (E7d). Le composant ne connaît AUCUNE URL : l'écran fait l'appel serveur (`onExport`)
// et traduit l'état de la table en paramètres propres à chaque export (le CSV serveur n'accepte ni la syntaxe de
// filtre D3 ni le tri). Le CSV des lignes chargées est fabriqué côté client, sans dépendance.
import type { FilterSpec, SortSpec } from "../core";

/** `.xlsx` n'est jamais fabriqué côté web (E7d-1) : il n'est proposé que si l'écran le fournit. */
export type ExportFormat = "csv" | "xlsx";
/** `loaded` : les lignes chargées (CSV client). `all` : toutes les lignes, côté serveur. */
export type ExportScope = "loaded" | "all";

/** Ce que l'écran reçoit. Colonnes AFFICHÉES, dans l'ordre affiché ; tri et filtres au format d'E7a. */
export interface ExportRequest {
  readonly format: ExportFormat;
  readonly columns: readonly string[];
  readonly sort: readonly SortSpec[];
  readonly filters: readonly FilterSpec[];
  readonly scope: ExportScope;
}

/** Le fichier reçu. `filename` est assaini par le composant avant l'enregistrement. */
export interface ExportFile {
  readonly filename: string;
  readonly blob: Blob;
}

/** Échec connu, traduit par le composant (`dataTable.errors.<code>`). */
export type ExportErrorCode = "export_network" | "export_forbidden" | "export_too_many_rows" | "export_failed";

export type ExportOutcome =
  | { readonly ok: true; readonly file: ExportFile }
  | { readonly ok: false; readonly code: ExportErrorCode };

/**
 * Fourni par l'écran. Annulable par `signal`. Rejeter la promesse (hors annulation) = `export_failed`.
 * Aucune donnée d'export n'est conservée par le composant une fois le fichier enregistré.
 */
export type ExportHandler = (request: ExportRequest, signal: AbortSignal) => Promise<ExportOutcome>;

export interface ExportProps {
  readonly onExport?: ExportHandler;
  /** Formats pris en charge par `onExport` (absent : aucun). `.xlsx` n'apparaît que s'il est listé. */
  readonly exportFormats?: readonly ExportFormat[];
  /** Nom de base des fichiers, déjà traduit (par exemple « factures »). */
  readonly exportName?: string;
}
