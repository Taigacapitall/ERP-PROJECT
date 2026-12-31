import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";
import { useTranslation } from "react-i18next";

import { useApi } from "@/app/api-context";
import { cn } from "@/lib/utils";
import { downloadBlob } from "@/components/data-table/export/download";
import { Button } from "@/components/ui/button";
import { Notification } from "@/components/ui/notification";
import { Progress as ProgressBar } from "@/components/ui/progress";
import { Table } from "@/features/accounting/shared";

import { confirmBatch, downloadReport, getProgress, listResults, type Batch } from "./api";
import { importKey, useCursor, useImportAccess } from "./hooks";
import { useCodeText } from "./labels";
import { Counts, Failure, Loading, Pager } from "./shared";


/** Suivi puis résultat d'un lot confirmé, avec reprise des lignes non importées. */
export function Execution({ batch }: { readonly batch: Batch }) {
  const { t } = useTranslation();
  const api = useApi();
  const client = useQueryClient();
  const code = useCodeText();
  const { entrepriseId, blocked, canCreate } = useImportAccess();
  const progress = useQuery({
    queryKey: importKey(entrepriseId, "progress", batch.id),
    queryFn: () => getProgress(api, batch.id),
  });
  const state = progress.data?.state;
  useEffect(() => {
    if (state !== undefined && state !== batch.state) void client.invalidateQueries({ queryKey: importKey(entrepriseId) });
  }, [state, batch.state, client, entrepriseId]);
  const confirm = useMutation({
    mutationFn: () => confirmBatch(api, batch.id),
    onSettled: () => void client.invalidateQueries({ queryKey: importKey(entrepriseId) }),
  });
  const report = useMutation({
    mutationFn: async () => {
      downloadBlob(await downloadReport(api, batch.id, "results"), `resultats_import_${batch.id}.csv`);
    },
  });
  const data = progress.data;
  if (data === undefined) {
    return progress.isError ? <Failure error={progress.error} onRetry={() => void progress.refetch()} /> : <Loading />;
  }
  const running = data.state === "running";
  const resumable = data.state === "partial" || data.state === "failed";
  const allowed = canCreate(batch.template);

  return (
    <>
      <ProgressBar
        label={t("imports.execution.progress")}
        value={data.processed}
        max={Math.max(data.total, 1)}
        text={t("imports.execution.ratio", { processed: data.processed, total: data.total })}
      />
      {running && (
        <p role="status" className="text-t-corps text-titre">
          {t(data.started_at === null ? "imports.execution.queued" : "imports.execution.running")}
        </p>
      )}
      {data.state === "succeeded" && <Notification tone="success" message={t("imports.execution.succeeded")} />}
      {data.state === "partial" && <Notification tone="warning" message={t("imports.execution.partial")} />}
      {data.state === "failed" && <Notification tone="error" message={t("imports.execution.failed")} />}
      {data.stop_code !== null && <p className="text-t-corps font-semibold text-titre">{code("reasons", data.stop_code)}</p>}
      <Counts
        items={[
          [t("imports.results.done"), data.done],
          [t("imports.results.conflict"), data.conflict],
          [t("imports.results.failed"), data.failed],
        ]}
      />
      {!allowed && (resumable || running) && <p className="text-t-corps font-semibold text-titre">{t("imports.preview.noRight")}</p>}
      <Failure error={progress.error ?? confirm.error ?? report.error} />
      <div className="flex flex-wrap gap-2">
        {running && (
          <Button disabled={progress.isFetching} onClick={() => void progress.refetch()}>
            {t("imports.execution.refresh")}
          </Button>
        )}
        {(resumable || running) && (
          <Button
            variant={running ? "contour" : "plein"}
            disabled={blocked || !allowed || confirm.isPending}
            onClick={() => {
              confirm.mutate();
            }}
          >
            {t(running ? "imports.execution.restart" : "imports.execution.resume")}
          </Button>
        )}
        {!running && (
          <Button
            variant="contour"
            disabled={blocked || report.isPending}
            onClick={() => {
              report.mutate();
            }}
          >
            {t("imports.execution.report")}
          </Button>
        )}
      </div>
      {!running && <Results batchId={batch.id} />}
    </>
  );
}

function Results({ batchId }: { readonly batchId: string }) {
  const { t } = useTranslation();
  const api = useApi();
  const code = useCodeText();
  const { entrepriseId } = useImportAccess();
  const cursor = useCursor();
  const query = useQuery({
    queryKey: importKey(entrepriseId, "results", batchId, cursor.after),
    queryFn: () => listResults(api, batchId, cursor.after),
  });
  const cell = cn("border-t border-bordure-champ px-3 py-2");
  return (
    <section className="flex flex-col gap-3">
      <h3 className="font-titre text-t-corps text-titre">{t("imports.execution.lines")}</h3>
      {query.isPending && <Loading />}
      <Failure error={query.error} onRetry={() => void query.refetch()} />
      {query.data !== undefined && (
        <Table
          label={t("imports.execution.lines")}
          headers={[t("imports.table.line"), t("imports.table.code"), t("imports.table.action"), t("imports.table.result")]}
        >
          {query.data.items.map((item) => (
            <tr key={item.line}>
              <td className={`${cell} tabular-nums`}>{item.line}</td>
              <td className={cell}>{item.code}</td>
              <td className={cell}>{t(`imports.actions.${item.action}`)}</td>
              <td className={cell}>
                {t(`imports.results.${item.result}`)}
                {item.reason !== null && <span className="block text-t-legende">{code("reasons", item.reason)}</span>}
              </td>
            </tr>
          ))}
        </Table>
      )}
      <Pager page={cursor.page} nextAfter={query.data?.next_after} onPrevious={cursor.previous} onNext={cursor.next} />
    </section>
  );
}
