import { useEffect, useRef, useState } from "react";

import { useApi } from "@/app/api-context";
import { downloadBlob } from "@/components/data-table/export/download";
import { safeFileName } from "@/components/data-table/export/filename";

import { downloadInvoicePdf } from "../api";

/** Télécharge le PDF ; une seule requête à la fois, abandonnée si le détail se ferme. */
export function useInvoicePdf(invoiceId: string) {
  const api = useApi();
  const controller = useRef<AbortController | null>(null);
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState<unknown>(null);
  useEffect(
    () => () => {
      controller.current?.abort();
    },
    [],
  );

  const download = async (baseName: string): Promise<void> => {
    if (controller.current !== null) return;
    const abort = new AbortController();
    controller.current = abort;
    setBusy(true);
    setFailure(null);
    try {
      const blob = await downloadInvoicePdf(api, invoiceId, abort.signal);
      // `downloadBlob` crée l'URL puis la révoque.
      if (!abort.signal.aborted) downloadBlob(blob, safeFileName(baseName, "pdf", invoiceId));
    } catch (error) {
      if (!abort.signal.aborted) setFailure(error);
    } finally {
      controller.current = null;
      setBusy(false);
    }
  };

  return { download, busy, failure };
}
