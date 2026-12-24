import type { QueryClient } from "@tanstack/react-query";

import { ventesKey } from "../keys";

/** Tout ce qui dépend de l'état d'une facture. `invoice-number` : un brouillon gagne un numéro à l'émission. */
const DEPENDENTS = ["invoices", "unpaid", "invoice-summary", "invoice-number", "statement", "unpaid-of-customer"] as const;

export function invalidateInvoiceData(queryClient: QueryClient, entrepriseId: string): void {
  for (const resource of DEPENDENTS) {
    void queryClient.invalidateQueries({ queryKey: ventesKey(entrepriseId, resource) });
  }
}

export function invoiceDetailKey(entrepriseId: string, invoiceId: string): readonly unknown[] {
  return ventesKey(entrepriseId, "invoice", invoiceId);
}
