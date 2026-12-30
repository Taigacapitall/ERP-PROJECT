import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";

import { useApi } from "@/app/api-context";
import { ErrorNote, Table } from "@/features/accounting/shared";
import { ScreenHeader } from "@/features/ventes/components/ScreenHeader";

import { listAlerts } from "./api";
import { amountCell, cell, stockKey, useStockAccess } from "./hooks";

export function AlertsScreen() {
  const { t } = useTranslation();
  const api = useApi();
  const { entrepriseId } = useStockAccess();
  const alerts = useQuery({ queryKey: stockKey(entrepriseId, "alerts"), queryFn: () => listAlerts(api) });
  return (
    <div className="flex flex-col gap-4">
      <ScreenHeader title={t("stock.alerts.heading")} />
      <p className="text-texte">{t("stock.alerts.help")}</p>
      <ErrorNote error={alerts.error} />
      {alerts.data?.length === 0 && <p className="text-texte">{t("stock.alerts.empty")}</p>}
      <Table label={t("stock.alerts.heading")} headers={[t("stock.code"), t("stock.name"), t("stock.onHand"), t("stock.threshold"), t("stock.unit")]}>
        {alerts.data?.map((alert) => (
          <tr key={alert.code}>
            <td className={cell}>{alert.code}</td>
            <td className={cell}>{alert.name}</td>
            <td className={amountCell}>{alert.quantity}</td>
            <td className={amountCell}>{alert.threshold}</td>
            <td className={cell}>{alert.unit}</td>
          </tr>
        ))}
      </Table>
    </div>
  );
}
