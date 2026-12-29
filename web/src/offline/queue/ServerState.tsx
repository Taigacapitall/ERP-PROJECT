import type { Operation } from "@vorpal/offline-core";
import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";

import { useApi } from "@/app/api-context";
import { Button } from "@/components/ui/button";
import { formatDate, formatMoney } from "@/lib/format";

import { useOfflineMode } from "../context";

import { readServerState, type Value } from "./readServerState";

export function ServerState({ operation }: { readonly operation: Operation }) {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const { disconnected } = useOfflineMode();
  const query = useQuery({
    queryKey: ["queue-state", operation.owner.companyId, operation.owner.userId, operation.entityId, operation.idempotencyKey],
    queryFn: () => readServerState(api, operation),
    enabled: !disconnected,
    networkMode: "always",
    staleTime: 0,
    gcTime: 0,
    retry: false,
  });

  const show = (value: Value): string => {
    if (value.type === "money") return formatMoney(value.money.amount, value.money.currency, i18n.language);
    if (value.type === "flag") return t(value.on ? "queue.server.yes" : "queue.server.no");
    if (value.type === "status") return t(`ventes.invoices.serverStatus.${value.status}`);
    return /^\d{4}-\d{2}-\d{2}$/.test(value.text) ? formatDate(value.text, i18n.language) : value.text;
  };

  return (
    <div className="flex flex-col gap-2">
      <h3 className="font-semibold text-titre">{t("queue.server.title")}</h3>
      {disconnected ? (
        <p>{t("queue.server.unavailable")}</p>
      ) : query.data === undefined ? (
        <p>{t(query.isError ? "queue.server.unavailable" : "queue.server.reading")}</p>
      ) : (
        query.data.map((part, index) => (
          <div key={`${part.about}-${String(index)}`}>
            <p className="font-semibold">{t(`queue.server.${part.about}`)}</p>
            {part.state !== "found" && <p>{t(`queue.server.${part.state}`)}</p>}
            <dl>
              {part.rows.map(([name, value]) => (
                <div key={name} className="flex flex-wrap gap-x-2">
                  <dt className="text-texte-secondaire">
                    {name === "active" || name === "number" || name === "state" || name === "total" || name === "paid" || name === "due"
                      ? t(`queue.server.${name}`)
                      : t(`queue.fields.${name}`)}
                  </dt>
                  <dd>{show(value)}</dd>
                </div>
              ))}
            </dl>
          </div>
        ))
      )}
      {!disconnected && (
        <Button variant="contour" onClick={() => void query.refetch()}>
          {t("queue.server.reload")}
        </Button>
      )}
    </div>
  );
}
