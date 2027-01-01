// Une ligne de commande : article du catalogue Stock (ou service non stocké) et TVA au choix.
import { useTranslation } from "react-i18next";

import { SelectField, TextField } from "@/features/ventes/components/fields";

import type { Catalog } from "./api";
import { vatFor, type DraftLine } from "./draft";

interface Props {
  readonly number: number;
  readonly line: DraftLine;
  readonly currency: string;
  readonly supplierId: string;
  readonly catalog: Catalog | undefined;
  readonly change: (patch: Partial<DraftLine>) => void;
}

export function OrderLineFields({ number, line, currency, supplierId, catalog, change }: Props) {
  const { t, i18n } = useTranslation();
  const fromCatalog = catalog?.stock_enabled === true && !line.service;
  const items = catalog?.items.filter((item) => item.is_active && item.currency === currency) ?? [];
  return (
    <fieldset className="flex flex-wrap items-end gap-3">
      <legend className="text-t-legende text-titre">{t("achats.line", { number })}</legend>
      {catalog?.stock_enabled === true && (
        <label className="flex items-center gap-2">
          <input type="checkbox" checked={line.service} onChange={(e) => { change({ service: e.target.checked, item_code: "" }); }} />
          {t("achats.service")}
        </label>
      )}
      {fromCatalog ? (
        <SelectField
          label={t("achats.item")}
          value={line.item_code}
          required
          onChange={(e) => {
            const item = items.find((found) => found.code === e.target.value);
            change({ item_code: e.target.value, ...(item === undefined ? {} : { designation: item.name }) });
          }}
        >
          <option value="">{t("achats.choose")}</option>
          {items.map((item) => (
            <option key={item.code} value={item.code}>{`${item.code} · ${item.name}`}</option>
          ))}
        </SelectField>
      ) : (
        <TextField label={t("achats.item")} value={line.item_code} required onChange={(e) => { change({ item_code: e.target.value }); }} />
      )}
      {fromCatalog && items.length === 0 && <p className="text-t-legende text-legende">{t("achats.noItem", { currency })}</p>}
      <TextField label={t("achats.designation")} value={line.designation} required onChange={(e) => { change({ designation: e.target.value }); }} />
      <TextField label={t("achats.quantity")} inputMode="decimal" value={line.quantity} required onChange={(e) => { change({ quantity: e.target.value }); }} />
      <TextField label={t("achats.price")} inputMode="decimal" value={line.unit_price_ht} required onChange={(e) => { change({ unit_price_ht: e.target.value }); }} />
      <SelectField label={t("achats.vat")} value={vatFor(catalog, supplierId, line.item_code, line.vat) ?? ""} onChange={(e) => { change({ vat: e.target.value }); }}>
        {catalog?.vat_choices.map((choice) => (
          <option key={choice.code} value={choice.code}>{i18n.language.startsWith("en") ? choice.label_en : choice.label_fr}</option>
        ))}
      </SelectField>
    </fieldset>
  );
}
