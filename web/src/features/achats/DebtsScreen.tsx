import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";

import { useApi } from "@/app/api-context";
import { amountCell, cell, useMoney } from "@/features/accounting/hooks";
import { ErrorNote, Table } from "@/features/accounting/shared";

import { listDebts } from "./api";
import { usePurchasing } from "./hooks";

export function DebtsScreen() {
  const { t } = useTranslation();
  const api = useApi();
  const money = useMoney();
  const { entrepriseId } = usePurchasing();
  const debts = useQuery({ queryKey: ["achats", entrepriseId, "debts"], queryFn: () => listDebts(api) });
  const withPayments = debts.data?.some((row) => row.paid != null) === true;
  const headers = [t("achats.supplier"), t("achats.currency"), t("achats.total")];
  if (withPayments) headers.push(t("achats.paid"), t("achats.remaining"));
  return (
    <div className="flex flex-col gap-4">
      <p>{t("achats.debtsNote")}</p>
      <ErrorNote error={debts.error} />
      {debts.isPending && <p role="status">{t("achats.loading")}</p>}
      {debts.data?.length === 0 && <p>{t("achats.empty")}</p>}
      {debts.data !== undefined && debts.data.length > 0 && (
        <Table label={t("achats.debts.title")} headers={headers}>
          {debts.data.map((row) => (
            <tr key={`${row.supplier_id}-${row.currency}`}>
              <td className={cell}>{row.supplier_name}</td>
              <td className={cell}>{row.currency}</td>
              <td className={amountCell}>{money(row.total_ttc, row.currency)}</td>
              {withPayments && <td className={amountCell}>{money(row.paid ?? "0", row.currency)}</td>}
              {withPayments && <td className={amountCell}>{money(row.remaining ?? row.total_ttc, row.currency)}</td>}
            </tr>
          ))}
        </Table>
      )}
    </div>
  );
}
