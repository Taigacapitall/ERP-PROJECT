import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type SubmitEvent } from "react";
import { useTranslation } from "react-i18next";

import { useApi } from "@/app/api-context";
import { Button } from "@/components/ui/button";
import { Notification } from "@/components/ui/notification";
import { cell } from "@/features/accounting/hooks";
import { ErrorNote, Table } from "@/features/accounting/shared";
import { useSession } from "@/features/auth/session/context";
import { listInvoices } from "@/features/ventes/api";
import { SelectField } from "@/features/ventes/components/fields";
import { ScreenHeader } from "@/features/ventes/components/ScreenHeader";
import { useIntent } from "@/features/ventes/hooks/useIntent";

import { listEntries, retryEntry, submitInvoice, type DgiEntry, type Scenario } from "./api";

const SCENARIOS = ["accept", "reject", "outage"] as const;
const GROUPS = [
  { id: "queue", statuses: ["pending", "sent", "retry"] },
  { id: "rejected", statuses: ["rejected"] },
  { id: "certified", statuses: ["certified"] },
] as const;
const CODES = [
  "validation_failed",
  "simulated_rejection",
  "device_unavailable",
  "invoice_cancelled",
  "incomplete_stamp",
] as const;

/** Les états et codes du serveur sont en majuscules ; les clés de traduction en minuscules. */
const statusKey = (status: DgiEntry["status"]) => status.toLowerCase() as Lowercase<DgiEntry["status"]>;


export function DgiScreen() {
  const session = useSession();
  const me = session.status === "authenticated" ? session.me : null;
  const entrepriseId = me?.entreprise?.id ?? "";
  const canCertify =
    me?.abonnement?.lecture_seule !== true && (me?.permissions.includes("dgi.certify") ?? false);
  return <DgiView key={entrepriseId} entrepriseId={entrepriseId} canCertify={canCertify} />;
}

function DgiView({ entrepriseId, canCertify }: { readonly entrepriseId: string; readonly canCertify: boolean }) {
  const { t } = useTranslation();
  const api = useApi();
  const client = useQueryClient();
  const intent = useIntent();
  const [invoiceId, setInvoiceId] = useState("");
  const [scenario, setScenario] = useState<Scenario>("accept");
  const entries = useQuery({ queryKey: ["dgi", entrepriseId, "entries"], queryFn: () => listEntries(api) });
  const invoices = useQuery({
    queryKey: ["dgi", entrepriseId, "invoices"],
    queryFn: ({ signal }) => listInvoices(api, [["limit", "100"]], signal),
    enabled: canCertify,
  });
  const act = useMutation({
    mutationFn: (action: { readonly type: "submit" | "retry"; readonly target: string; readonly scenario: Scenario }) => {
      const { idempotencyKey } = intent.forPayload(action);
      return action.type === "submit"
        ? submitInvoice(api, action.target, action.scenario, idempotencyKey)
        : retryEntry(api, action.target, action.scenario, idempotencyKey);
    },
    onSuccess: () => {
      intent.done();
    },
    onSettled: () => client.invalidateQueries({ queryKey: ["dgi", entrepriseId] }),
  });

  const known = new Set(entries.data?.map((entry) => entry.serial_number));
  const candidates = (invoices.data?.items ?? []).flatMap((item) =>
    item.number !== null && ["validated", "certified"].includes(item.status.toLowerCase()) && !known.has(item.number)
      ? [{ id: item.id, number: item.number }]
      : [],
  );

  function submit(event: SubmitEvent) {
    event.preventDefault();
    if (invoiceId !== "") act.mutate({ type: "submit", target: invoiceId, scenario });
  }

  const reason = (entry: DgiEntry) => {
    if (entry.error_code === null) return "";
    const code = CODES.find((candidate) => candidate === entry.error_code?.toLowerCase());
    return `${entry.error_code} — ${t(`dgi.codes.${code ?? "other"}`)}`;
  };

  return (
    <div className="flex flex-col gap-6">
      <Notification tone="warning" message={t("dgi.banner")} />
      <ErrorNote error={entries.error ?? invoices.error ?? act.error} />
      {canCertify && (
        <form onSubmit={submit} className="flex flex-wrap items-end gap-4">
          <SelectField label={t("dgi.invoice")} value={invoiceId} onChange={(e) => { setInvoiceId(e.target.value); }}>
            <option value="">{t("dgi.choose")}</option>
            {candidates.map((item) => (
              <option key={item.id} value={item.id}>
                {item.number}
              </option>
            ))}
          </SelectField>
          <SelectField
            label={t("dgi.scenario")}
            value={scenario}
            onChange={(e) => { setScenario(e.target.value as Scenario); }}
          >
            {SCENARIOS.map((value) => (
              <option key={value} value={value}>
                {t(`dgi.scenarios.${value}`)}
              </option>
            ))}
          </SelectField>
          <Button type="submit" disabled={act.isPending || invoiceId === ""}>
            {t("dgi.submit")}
          </Button>
        </form>
      )}
      {entries.isPending && <p role="status">{t("dgi.loading")}</p>}
      {entries.data !== undefined &&
        GROUPS.map((group) => {
          const rows = entries.data.filter((entry) => (group.statuses as readonly string[]).includes(statusKey(entry.status)));
          const title = t(`dgi.groups.${group.id}`);
          return (
            <section key={group.id} className="flex flex-col gap-2">
              <ScreenHeader title={title} />
              {rows.length === 0 ? (
                <p className="text-t-corps text-texte">{t("dgi.empty")}</p>
              ) : (
                <Table
                  label={title}
                  headers={[t("dgi.number"), t("dgi.status"), t("dgi.attempts"), t("dgi.detail"), t("dgi.action")]}
                >
                  {rows.map((entry) => (
                    <tr key={entry.serial_number}>
                      <td className={cell}>{entry.serial_number}</td>
                      <td className={cell}>{t(`dgi.statuses.${statusKey(entry.status)}`)}</td>
                      <td className={cell}>{entry.attempts}</td>
                      <td className={cell}>{entry.simulation_code ?? reason(entry)}</td>
                      <td className={cell}>
                        {canCertify && statusKey(entry.status) !== "certified" && (
                          <Button
                            type="button"
                            variant="contour"
                            disabled={act.isPending}
                            aria-label={t("dgi.retryOf", { number: entry.serial_number })}
                            onClick={() => { act.mutate({ type: "retry", target: entry.serial_number, scenario }); }}
                          >
                            {t("dgi.retry")}
                          </Button>
                        )}
                      </td>
                    </tr>
                  ))}
                </Table>
              )}
            </section>
          );
        })}
    </div>
  );
}
