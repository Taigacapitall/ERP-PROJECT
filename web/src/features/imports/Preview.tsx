import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { useApi } from "@/app/api-context";
import { cn } from "@/lib/utils";
import { downloadBlob } from "@/components/data-table/export/download";
import { Button } from "@/components/ui/button";
import { FilterGroup } from "@/components/ui/filter-group";
import { Table } from "@/features/accounting/shared";
import { ConfirmDialog } from "@/features/ventes/components/ConfirmDialog";

import { cancelBatch, confirmBatch, downloadReport, listLines, type Batch, type Line, type LineAction, type Template } from "./api";
import { importKey, useCursor, useImportAccess } from "./hooks";
import { useCodeText, useFieldLabel } from "./labels";
import { Counts, Failure, Loading, Pager } from "./shared";

const ACTIONS: readonly LineAction[] = ["create", "update", "skip", "reject"];
const ALL = "all";

export function Preview({ batch, template }: { readonly batch: Batch; readonly template: Template | undefined }) {
  const { t } = useTranslation();
  const api = useApi();
  const client = useQueryClient();
  const code = useCodeText();
  const { entrepriseId, blocked, canCreate } = useImportAccess();
  const [confirming, setConfirming] = useState<"import" | "cancel" | null>(null);
  const refresh = () => void client.invalidateQueries({ queryKey: importKey(entrepriseId) });
  const done = () => {
    setConfirming(null);
    refresh();
  };
  const confirm = useMutation({ mutationFn: () => confirmBatch(api, batch.id), onSettled: done });
  const cancel = useMutation({ mutationFn: () => cancelBatch(api, batch.id), onSettled: done });
  const report = useMutation({
    mutationFn: async () => {
      downloadBlob(await downloadReport(api, batch.id, "preview"), `rapport_import_${batch.id}.csv`);
    },
  });
  const count = batch.counts.create + batch.counts.update;
  const allowed = canCreate(batch.template);

  return (
    <>
      <Counts
        items={[
          [t("imports.counts.total"), batch.counts.total],
          [t("imports.actions.create"), batch.counts.create],
          [t("imports.actions.update"), batch.counts.update],
          [t("imports.actions.skip"), batch.counts.skip],
          [t("imports.actions.reject"), batch.counts.reject],
          [t("imports.counts.warnings"), batch.counts.with_warnings],
          [t("imports.counts.blank"), batch.counts.blank_lines],
        ]}
      />
      {batch.file_warnings.length > 0 && (
        <ul className="list-disc pl-5 text-t-corps text-titre">
          {batch.file_warnings.map((warning) => (
            <li key={warning}>{code("fileWarnings", warning)}</li>
          ))}
        </ul>
      )}
      <Lines batchId={batch.id} template={template} />
      {!allowed && <p className="text-t-corps font-semibold text-titre">{t("imports.preview.noRight")}</p>}
      {count === 0 && <p className="text-t-corps text-titre">{t("imports.preview.nothing")}</p>}
      <Failure error={confirm.error ?? cancel.error ?? report.error} />
      <div className="flex flex-wrap gap-2">
        <Button
          disabled={blocked || !allowed || count === 0 || confirm.isPending}
          onClick={() => {
            setConfirming("import");
          }}
        >
          {t("imports.preview.confirm", { count })}
        </Button>
        <Button
          variant="contour"
          disabled={blocked || report.isPending}
          onClick={() => {
            report.mutate();
          }}
        >
          {t("imports.preview.report")}
        </Button>
        <Button
          variant="contour"
          disabled={blocked || cancel.isPending}
          onClick={() => {
            setConfirming("cancel");
          }}
        >
          {t("imports.preview.cancel")}
        </Button>
      </div>
      <ConfirmDialog
        open={confirming === "import"}
        title={t("imports.preview.confirmTitle")}
        description={t("imports.preview.confirmBody", { create: batch.counts.create, update: batch.counts.update })}
        confirmLabel={t("imports.preview.confirmAction")}
        busy={confirm.isPending}
        onConfirm={() => {
          confirm.mutate();
        }}
        onCancel={() => {
          setConfirming(null);
        }}
      />
      <ConfirmDialog
        open={confirming === "cancel"}
        title={t("imports.preview.cancelTitle")}
        description={t("imports.preview.cancelBody")}
        confirmLabel={t("imports.preview.cancel")}
        busy={cancel.isPending}
        onConfirm={() => {
          cancel.mutate();
        }}
        onCancel={() => {
          setConfirming(null);
        }}
      />
    </>
  );
}

function Lines({ batchId, template }: { readonly batchId: string; readonly template: Template | undefined }) {
  const { t } = useTranslation();
  const api = useApi();
  const { entrepriseId } = useImportAccess();
  const cursor = useCursor();
  const [action, setAction] = useState<LineAction | null>(null);
  const query = useQuery({
    queryKey: importKey(entrepriseId, "lines", batchId, action, cursor.after),
    queryFn: () => listLines(api, batchId, cursor.after, action),
  });

  return (
    <section className="flex flex-col gap-3">
      <h3 className="font-titre text-t-corps text-titre">{t("imports.preview.lines")}</h3>
      <FilterGroup
        label={t("imports.preview.filter")}
        selected={action ?? ALL}
        onSelect={(id) => {
          setAction(id === ALL ? null : (id as LineAction));
          cursor.reset();
        }}
        options={[{ id: ALL, label: t("imports.preview.all") }, ...ACTIONS.map((id) => ({ id, label: t(`imports.actions.${id}`) }))]}
      />
      {query.isPending && <Loading />}
      <Failure error={query.error} onRetry={() => void query.refetch()} />
      {query.data?.items.length === 0 && <p className="text-t-corps text-texte">{t("imports.preview.empty")}</p>}
      {query.data !== undefined && query.data.items.length > 0 && (
        <Table
          label={t("imports.preview.lines")}
          headers={[t("imports.table.line"), t("imports.table.code"), t("imports.table.name"), t("imports.table.action"), t("imports.table.details")]}
        >
          {query.data.items.map((line) => (
            <Row key={line.line} line={line} template={template} />
          ))}
        </Table>
      )}
      <Pager page={cursor.page} nextAfter={query.data?.next_after} onPrevious={cursor.previous} onNext={cursor.next} />
    </section>
  );
}

function Row({ line, template }: { readonly line: Line; readonly template: Template | undefined }) {
  const { t } = useTranslation();
  const field = useFieldLabel(template);
  const code = useCodeText();
  const cell = cn("border-t border-bordure-champ px-3 py-2 align-top");
  return (
    <tr>
      <td className={`${cell} tabular-nums`}>{line.line}</td>
      <td className={cell}>{line.code}</td>
      <td className={cell}>{line.name}</td>
      <td className={cell}>{t(`imports.actions.${line.action}`)}</td>
      <td className={cell}>
        <ul>
          {line.problems.map((problem, index) => (
            <li key={index} className={problem.severity === "error" ? "font-semibold text-titre" : undefined}>
              {t(`imports.severity.${problem.severity}`, {
                message:
                  problem.field === null
                    ? code("problems", problem.code)
                    : t("imports.preview.fieldProblem", { field: field(problem.field), message: code("problems", problem.code) }),
              })}
            </li>
          ))}
          {line.differences.map((difference) => (
            <li key={difference.field}>
              {t("imports.preview.difference", {
                field: field(difference.field),
                before: difference.before ?? t("imports.preview.emptyValue"),
                after: difference.after ?? t("imports.preview.emptyValue"),
              })}
            </li>
          ))}
        </ul>
      </td>
    </tr>
  );
}
