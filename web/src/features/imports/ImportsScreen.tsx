import { useQuery } from "@tanstack/react-query";
import { useEffect, useRef } from "react";
import { useTranslation } from "react-i18next";
import { useSearchParams } from "react-router";

import { useApi } from "@/app/api-context";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Card, CardTitle } from "@/components/ui/card";
import { OfflineBanner } from "@/components/ui/offline-banner";
import { Table } from "@/features/accounting/shared";
import { formatDateTime } from "@/lib/format";
import { pickLabel } from "@/lib/labels";

import { getBatch, listBatches, listTemplates, type Batch, type Template } from "./api";
import { Execution } from "./Execution";
import { importKey, useImportAccess } from "./hooks";
import { NewImport } from "./NewImport";
import { Preview } from "./Preview";
import { Failure, Loading } from "./shared";

const LOT = "lot";

export function ImportsScreen() {
  const { t } = useTranslation();
  const { entrepriseId, canImport, offline, readOnly } = useImportAccess();
  if (!canImport) return <p className="text-t-corps text-titre">{t("imports.forbidden")}</p>;
  return (
    <div key={entrepriseId} className="flex flex-col gap-6">
      {offline && <OfflineBanner message={t("imports.offline")} />}
      {readOnly && <p className="text-t-corps font-semibold text-titre">{t("imports.readOnly")}</p>}
      <Home />
    </div>
  );
}

function Home() {
  const api = useApi();
  const { entrepriseId, canView } = useImportAccess();
  const [params, setParams] = useSearchParams();
  const batchId = params.get(LOT);
  const templates = useQuery({
    queryKey: importKey(entrepriseId, "templates"),
    queryFn: () => listTemplates(api),
  });
  const usable = (templates.data ?? []).filter((item) => canView(item.id));
  const open = (id: string | null) => {
    setParams(id === null ? {} : { [LOT]: id });
  };

  if (templates.data === undefined) {
    return templates.isError ? <Failure error={templates.error} onRetry={() => void templates.refetch()} /> : <Loading />;
  }
  if (batchId !== null) {
    return <BatchView key={batchId} batchId={batchId} templates={usable} onBack={() => { open(null); }} />;
  }
  return <Start templates={usable} onOpen={open} />;
}

function Start({ templates, onOpen }: { readonly templates: readonly Template[]; readonly onOpen: (id: string) => void }) {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const { entrepriseId } = useImportAccess();
  const batches = useQuery({ queryKey: importKey(entrepriseId, "batches"), queryFn: () => listBatches(api) });
  const cell = cn("border-t border-bordure-champ px-3 py-2");
  const name = (batch: Batch) => {
    const found = templates.find((item) => item.id === batch.template);
    return found === undefined ? batch.template : pickLabel(found.label, i18n.resolvedLanguage);
  };
  return (
    <>
      {templates.length === 0 ? (
        <p className="text-t-corps text-titre">{t("imports.noTemplate")}</p>
      ) : (
        <NewImport templates={templates} onCreated={onOpen} />
      )}
      <Card className="flex flex-col gap-3">
        <CardTitle>{t("imports.recent.title")}</CardTitle>
        {batches.isPending && <Loading />}
        <Failure error={batches.error} onRetry={() => void batches.refetch()} />
        {batches.data?.length === 0 && <p className="text-t-corps text-texte">{t("imports.recent.empty")}</p>}
        {batches.data !== undefined && batches.data.length > 0 && (
          <Table
            label={t("imports.recent.title")}
            headers={[t("imports.recent.date"), t("imports.new.template"), t("imports.recent.rows"), t("imports.recent.state"), t("imports.recent.actions")]}
          >
            {batches.data.map((batch) => (
              <tr key={batch.id}>
                <td className={cell}>{formatDateTime(batch.created_at, i18n.language)}</td>
                <td className={cell}>{name(batch)}</td>
                <td className={`${cell} tabular-nums`}>{batch.counts.total}</td>
                <td className={cell}>{t(`imports.states.${batch.state}`)}</td>
                <td className={cell}>
                  <Button
                    variant="contour"
                    aria-label={t("imports.recent.openOne", { name: name(batch), date: formatDateTime(batch.created_at, i18n.language) })}
                    onClick={() => {
                      onOpen(batch.id);
                    }}
                  >
                    {t("imports.recent.open")}
                  </Button>
                </td>
              </tr>
            ))}
          </Table>
        )}
      </Card>
    </>
  );
}

function BatchView({ batchId, templates, onBack }: { readonly batchId: string; readonly templates: readonly Template[]; readonly onBack: () => void }) {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const { entrepriseId } = useImportAccess();
  const query = useQuery({
    queryKey: importKey(entrepriseId, "batch", batchId),
    queryFn: () => getBatch(api, batchId),
  });
  const batch = query.data;
  const template = templates.find((item) => item.id === batch?.template);
  // Changement d'étape sans changement de page : le titre reprend le focus (clavier, lecteur d'écran).
  const heading = useRef<HTMLHeadingElement>(null);
  const state = batch?.state;
  useEffect(() => {
    if (state !== undefined) heading.current?.focus();
  }, [state]);

  return (
    <Card className="flex flex-col gap-4">
      <div>
        <Button variant="contour" onClick={onBack}>
          {t("imports.back")}
        </Button>
      </div>
      {query.isPending && <Loading />}
      <Failure error={query.error} onRetry={() => void query.refetch()} />
      {batch !== undefined && (
        <>
          <h2 ref={heading} tabIndex={-1} className="font-titre text-t-h2 text-titre">
            {t("imports.batch.title", {
              name: template === undefined ? batch.template : pickLabel(template.label, i18n.resolvedLanguage),
              state: t(`imports.states.${batch.state}`),
            })}
          </h2>
          {batch.state === "ready" && <Preview batch={batch} template={template} />}
          {batch.state === "validating" && (
            <div className="flex flex-col items-start gap-2">
              <Loading />
              <Button variant="contour" onClick={() => void query.refetch()}>
                {t("imports.execution.refresh")}
              </Button>
            </div>
          )}
          {batch.state === "expired" && <p className="text-t-corps text-titre">{t("imports.batch.expired")}</p>}
          {batch.state === "cancelled" && <p className="text-t-corps text-titre">{t("imports.batch.cancelled")}</p>}
          {(batch.state === "running" || batch.state === "succeeded" || batch.state === "partial" || batch.state === "failed") && (
            <Execution batch={batch} />
          )}
        </>
      )}
    </Card>
  );
}
