// Ce qui empêcherait la réception d'entrer en stock, et le moyen de le corriger. Le serveur reste l'autorité.
import { useTranslation } from "react-i18next";

import { useApi } from "@/app/api-context";
import { Button } from "@/components/ui/button";
import { ErrorNote } from "@/features/accounting/shared";
import { useSession } from "@/features/auth/session/context";
import { createItem, createWarehouse, setItemActive, setWarehouseActive, type NewItem } from "@/features/stock/api";

import type { PurchaseOrder } from "./api";
import { useWrite } from "./hooks";
import type { Issue } from "./issues";

export function ReceiptIssues({ order, issues }: { readonly order: PurchaseOrder; readonly issues: readonly Issue[] }) {
  const { t } = useTranslation();
  const api = useApi();
  const session = useSession();
  const permissions = session.status === "authenticated" ? session.me.permissions : [];
  const fix = useWrite(async (issue: Issue) => {
    if (issue.kind === "warehouseMissing") await createWarehouse(api, issue.code, t("achats.mainWarehouse"));
    else if (issue.kind === "warehouseInactive") await setWarehouseActive(api, issue.code, true);
    else if (issue.kind === "itemInactive") await setItemActive(api, issue.code, true);
    else await createItem(api, { code: issue.code, name: issue.name, currency: order.currency } as NewItem);
  });
  if (issues.length === 0) return null;
  return (
    <div role="alert" className="flex flex-col items-start gap-2">
      <ErrorNote error={fix.error} />
      {issues.map((issue) => {
        const allowed = permissions.includes(issue.kind === "itemMissing" ? "stock.create" : "stock.admin");
        return (
          <div key={`${issue.kind}-${issue.code}`} className="flex flex-wrap items-center gap-2">
            <p>{t(`achats.issues.${issue.kind}`, { code: issue.code, currency: order.currency })}</p>
            {issue.kind !== "currency" &&
              (allowed ? (
                <Button variant="contour" disabled={fix.isPending} onClick={() => { fix.mutate(issue); }}>
                  {t(`achats.fixes.${issue.kind}`, { code: issue.code })}
                </Button>
              ) : (
                <p className="text-t-legende text-legende">{t("achats.askStock")}</p>
              ))}
          </div>
        );
      })}
    </div>
  );
}
