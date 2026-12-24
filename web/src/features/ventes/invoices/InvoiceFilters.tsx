import { useTranslation } from "react-i18next";

import { CustomerCombobox, type CustomerChoice } from "../components/CustomerCombobox";
import { SelectField, TextField } from "../components/fields";

import { INVOICE_STATUSES, INVOICE_TYPES, CURRENCIES } from "./columns";
import type { InvoiceBarFilters } from "./invoiceExport";

export interface InvoiceFiltersProps {
  readonly value: InvoiceBarFilters;
  readonly customer: CustomerChoice | null;
  readonly onChange: (value: InvoiceBarFilters) => void;
  readonly onCustomerChange: (customer: CustomerChoice | null) => void;
}

const CUSTOMER_LIMIT = "20";

export function InvoiceFilters({ value, customer, onChange, onCustomerChange }: InvoiceFiltersProps) {
  const { t } = useTranslation();
  const change = (name: keyof InvoiceBarFilters) => (event: { readonly target: { readonly value: string } }) => {
    // Les valeurs viennent des `option` ci-dessous ou d'un champ date.
    onChange({ ...value, [name]: event.target.value });
  };
  return (
    <>
      <SelectField label={t("ventes.invoices.filters.status")} value={value.status} onChange={change("status")}>
        <option value="">{t("ventes.invoices.filters.all")}</option>
        {INVOICE_STATUSES.map((status) => (
          <option key={status} value={status}>
            {t(`ventes.invoices.serverStatus.${status}`)}
          </option>
        ))}
      </SelectField>
      <SelectField label={t("ventes.invoices.filters.type")} value={value.type} onChange={change("type")}>
        <option value="">{t("ventes.invoices.filters.all")}</option>
        {INVOICE_TYPES.map((type) => (
          <option key={type} value={type}>
            {t(`ventes.invoices.type.${type}`)}
          </option>
        ))}
      </SelectField>
      <SelectField label={t("ventes.invoices.filters.currency")} value={value.currency} onChange={change("currency")}>
        <option value="">{t("ventes.invoices.filters.all")}</option>
        {CURRENCIES.map((code) => (
          <option key={code} value={code}>
            {t(`ventes.customers.currency.${code}`)}
          </option>
        ))}
      </SelectField>
      <TextField label={t("ventes.invoices.filters.from")} type="date" value={value.from} onChange={change("from")} />
      <TextField label={t("ventes.invoices.filters.to")} type="date" value={value.to} onChange={change("to")} />
      <CustomerCombobox
        label={t("ventes.invoices.columns.customer")}
        value={customer}
        onChange={onCustomerChange}
        limit={CUSTOMER_LIMIT}
      />
    </>
  );
}
