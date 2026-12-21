// État d'un export (E7d) : un seul à la fois, annulable, jamais de donnée gardée une fois le fichier enregistré.
import { useCallback, useEffect, useRef, useState } from "react";

import type { ColumnDef, DecimalSeparator, FilterSpec, SortSpec, TableLanguage } from "../core";

import { buildCsv } from "./csv";
import { downloadBlob, type Downloader } from "./download";
import { isoToday, safeFileName } from "./filename";
import type { ExportErrorCode, ExportFormat, ExportHandler, ExportScope } from "./types";

export type ExportEvent =
  | { readonly kind: "done"; readonly file: string; readonly rows: number | null }
  | { readonly kind: "cancelled" }
  | { readonly kind: "error"; readonly code: ExportErrorCode };

export interface ExportArgs<Row> {
  readonly onExport: ExportHandler | undefined;
  readonly name: string;
  /** Colonnes AFFICHÉES, dans l'ordre affiché. */
  readonly columns: readonly ColumnDef<Row>[];
  readonly sort: readonly SortSpec[];
  readonly filters: readonly FilterSpec[];
  /** Lignes à écrire dans le CSV client, calculées à la demande (jamais à chaque rendu). */
  readonly getRows: () => readonly Row[];
  readonly language: TableLanguage;
  readonly decimalSeparator: DecimalSeparator | undefined;
  readonly download?: Downloader;
  readonly onEvent: (event: ExportEvent) => void;
}

const isAbort = (error: unknown) => error instanceof DOMException && error.name === "AbortError";

export function useExport<Row>(args: ExportArgs<Row>) {
  const [running, setRunning] = useState(false);
  const controller = useRef<AbortController | null>(null);
  const latest = useRef(args);
  useEffect(() => {
    latest.current = args;
  });
  useEffect(
    () => () => {
      controller.current?.abort();
    },
    [],
  );

  const cancel = useCallback(() => {
    controller.current?.abort();
  }, []);

  const start = useCallback(async (format: ExportFormat, scope: ExportScope): Promise<void> => {
    if (controller.current !== null) return;
    const current = latest.current;
    const save = current.download ?? downloadBlob;
    const stem = `${current.name}-${isoToday()}`;
    if (scope === "loaded") {
      // CSV client : lignes déjà chargées, fabriqué ici, sans dépendance et sans appel réseau.
      const rows = current.getRows();
      const options = current.decimalSeparator === undefined ? { language: current.language } : { language: current.language, decimalSeparator: current.decimalSeparator };
      const file = safeFileName(stem, "csv", "export");
      save(new Blob([buildCsv(rows, current.columns, options)], { type: "text/csv;charset=utf-8" }), file);
      current.onEvent({ kind: "done", file, rows: rows.length });
      return;
    }
    if (current.onExport === undefined) return;
    const abort = new AbortController();
    controller.current = abort;
    setRunning(true);
    try {
      const outcome = await current.onExport(
        { format, columns: current.columns.map((column) => column.id), sort: current.sort, filters: current.filters, scope },
        abort.signal,
      );
      if (abort.signal.aborted) {
        current.onEvent({ kind: "cancelled" });
      } else if (outcome.ok) {
        const file = safeFileName(outcome.file.filename, format, "export");
        save(outcome.file.blob, file);
        current.onEvent({ kind: "done", file, rows: null });
      } else {
        current.onEvent({ kind: "error", code: outcome.code });
      }
    } catch (error) {
      current.onEvent(abort.signal.aborted || isAbort(error) ? { kind: "cancelled" } : { kind: "error", code: "export_failed" });
    } finally {
      controller.current = null;
      setRunning(false);
    }
  }, []);

  return { running, start, cancel };
}
