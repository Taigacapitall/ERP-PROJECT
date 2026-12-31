import { useState, type SubmitEvent } from "react";
import { useTranslation } from "react-i18next";

import { useApi } from "@/app/api-context";
import { Button } from "@/components/ui/button";
import { cell } from "@/features/accounting/hooks";
import { ErrorNote, Table } from "@/features/accounting/shared";
import { SelectField, TextField } from "@/features/ventes/components/fields";
import { useIntent } from "@/features/ventes/hooks/useIntent";

import { createSupplier, listSuppliers, setSupplierActive, type NewSupplier } from "./api";
import { usePages, usePurchasing, useWrite } from "./hooks";
import { More } from "./shared";

const CURRENCIES = ["USD", "CDF"] as const;

export function SuppliersScreen() {
  const { t } = useTranslation();
  const api = useApi();
  const access = usePurchasing();
  const intent = useIntent();
  const list = usePages("suppliers", listSuppliers);
  const [name, setName] = useState("");
  const [nif, setNif] = useState("");
  const [currency, setCurrency] = useState<"USD" | "CDF">("USD");
  const create = useWrite(
    async () => {
      const payload = { name, nif: nif === "" ? null : nif, preferred_currency: currency, payment_terms_days: 30 };
      const { id, idempotencyKey } = intent.forPayload(payload);
      await createSupplier(api, { id, ...payload } satisfies NewSupplier, idempotencyKey);
    },
    () => {
      intent.done();
      setName("");
      setNif("");
    },
  );
  const toggle = useWrite((row: { id: string; active: boolean }) => setSupplierActive(api, row.id, row.active));

  function submit(event: SubmitEvent) {
    event.preventDefault();
    create.mutate(undefined);
  }

  return (
    <div className="flex flex-col gap-4">
      <ErrorNote error={list.error ?? create.error ?? toggle.error} />
      {access.canCreate && (
        <form onSubmit={submit} className="flex flex-wrap items-end gap-4">
          <TextField label={t("achats.name")} value={name} required onChange={(e) => { setName(e.target.value); }} />
          <TextField label={t("achats.nif")} value={nif} onChange={(e) => { setNif(e.target.value); }} />
          <SelectField label={t("achats.currency")} value={currency} onChange={(e) => { setCurrency(e.target.value as "USD" | "CDF"); }}>
            {CURRENCIES.map((code) => (
              <option key={code} value={code}>{code}</option>
            ))}
          </SelectField>
          <Button type="submit" disabled={create.isPending}>{t("achats.addSupplier")}</Button>
        </form>
      )}
      {list.isPending && <p role="status">{t("achats.loading")}</p>}
      {list.data !== undefined && list.rows.length === 0 && <p>{t("achats.empty")}</p>}
      {list.rows.length > 0 && (
        <Table label={t("achats.suppliers.title")} headers={[t("achats.name"), t("achats.nif"), t("achats.currency"), t("achats.status"), t("achats.action")]}>
          {list.rows.map((row) => (
            <tr key={row.id}>
              <td className={cell}>{row.name}</td>
              <td className={cell}>{row.nif}</td>
              <td className={cell}>{row.preferred_currency}</td>
              <td className={cell}>{t(row.is_active ? "achats.active" : "achats.inactive")}</td>
              <td className={cell}>
                {access.canAdmin && (
                  <Button variant="contour" disabled={toggle.isPending} onClick={() => { toggle.mutate({ id: row.id, active: !row.is_active }); }}>
                    {t(row.is_active ? "achats.deactivate" : "achats.activate", { name: row.name })}
                  </Button>
                )}
              </td>
            </tr>
          ))}
        </Table>
      )}
      <More list={list} />
    </div>
  );
}
