import { useTranslation } from "react-i18next";

import { formatMoney } from "@/lib/format";

import type { Invoice } from "../api";

import { formatQuantity } from "./decimal";

const COLUMNS = ["designation", "quantity", "unitPrice", "discount", "tax"] as const;
const HEADER_SCOPE = "col";

/** Lignes telles que renvoyées. Le serveur ne donne pas de total par ligne : aucun n'est calculé (R4). */
export function InvoiceLines({ lines }: { readonly lines: Invoice["lines"] }) {
  const { t, i18n } = useTranslation();
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-t-tableau">
        <caption className="sr-only">{t("ventes.invoices.detail.lines")}</caption>
        <thead className="bg-entete-tableau text-titre">
          <tr>
            {COLUMNS.map((name) => (
              <th key={name} scope={HEADER_SCOPE} className="px-2 py-1 text-left font-semibold">
                {t(`ventes.invoices.detail.line.${name}`)}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {lines.map((line, index) => (
            <tr key={index} className="border-b border-filet">
              <td className="px-2 py-1">{line.designation}</td>
              <td className="px-2 py-1 tabular-nums">{formatQuantity(line.quantity, i18n.language)}</td>
              <td className="px-2 py-1 tabular-nums">
                {formatMoney(line.unit_price_ht.amount, line.unit_price_ht.currency, i18n.language)}
              </td>
              <td className="px-2 py-1 tabular-nums">
                {t("ventes.invoices.detail.percent", { value: formatQuantity(line.discount_percent, i18n.language) })}
              </td>
              <td className="px-2 py-1">{line.tax_group}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
