import type { Catalog } from "./api";

export interface DraftLine {
  readonly item_code: string;
  readonly designation: string;
  readonly quantity: string;
  readonly unit_price_ht: string;
  /** Code de TVA choisi ; vide : préremplissage. */
  readonly vat: string;
  readonly service: boolean;
}

/** Choix explicite, sinon dernier choix pour l'article, puis pour le fournisseur, puis le premier configuré. */
export function vatFor(catalog: Catalog | undefined, supplierId: string, itemCode: string, chosen: string): string | null {
  if (chosen !== "") return chosen;
  return catalog?.item_vat[itemCode.trim().toUpperCase()] ?? catalog?.supplier_vat[supplierId] ?? catalog?.vat_choices[0]?.code ?? null;
}
