import type { FilterSpec } from "@/components/data-table/types";

import type { Invoice, InvoiceExportParams } from "../api";

/** Filtres de la barre d'actions. Chaîne vide : pas de filtre. */
export interface InvoiceBarFilters {
  readonly status: "" | Invoice["status"];
  readonly type: "" | Invoice["invoice_type"];
  readonly currency: string;
  readonly from: string;
  readonly to: string;
  readonly customerId: string;
}

export const NO_BAR_FILTERS: InvoiceBarFilters = { status: "", type: "", currency: "", from: "", to: "", customerId: "" };

/**
 * C-7 : `null` si un filtre actif ne s'exprime pas dans l'export serveur (devise, ou tout filtre de la grille,
 * qui ne porte que sur le numéro). Jamais un export plus large que l'écran.
 */
export function toExportParams(bar: InvoiceBarFilters, gridFilters: readonly FilterSpec[]): InvoiceExportParams | null {
  if (gridFilters.length > 0 || bar.currency !== "") return null;
  return {
    ...(bar.customerId === "" ? {} : { customer_id: bar.customerId }),
    ...(bar.status === "" ? {} : { status: bar.status }),
    ...(bar.type === "" ? {} : { invoice_type: bar.type }),
    ...(bar.from === "" ? {} : { date_from: bar.from }),
    ...(bar.to === "" ? {} : { date_to: bar.to }),
  };
}
