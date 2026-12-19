import { vi } from "vitest";

import type { CommitHandler, CommitOutcome, RowChange } from "@/components/data-table/edit/types";
import type { GridColumn } from "@/components/data-table/grid/types";

/** Un client : le premier usage réel de l'édition (E4). `code` n'est pas modifiable. */
export interface Customer {
  readonly id: string;
  readonly code: string;
  readonly name: string;
  readonly city: string | null;
  readonly status: "active" | "inactive";
  readonly limit: string;
  readonly currency: string;
  readonly since: string;
  readonly version: string;
}

export const STATUS = [
  { value: "active", label: "Actif" },
  { value: "inactive", label: "Inactif" },
] as const;

const row = (n: number, name: string, city: string | null, status: Customer["status"], limit: string, since: string): Customer => ({
  id: `c-${String(n)}`,
  code: `CL-00${String(n)}`,
  name,
  city,
  status,
  limit,
  currency: "USD",
  since,
  version: `v${String(n)}`,
});

export const CUSTOMERS: readonly Customer[] = [
  row(1, "Société Kasaï Négo", "Lubumbashi", "active", "1240.00", "2026-03-10"),
  row(2, "Étoile du Sud", null, "active", "500.50", "2026-01-05"),
  row(3, 'Chez "Paul"\tSARL', "Kolwezi", "inactive", "0", "2026-02-20"),
  row(4, "Delta", "Likasi", "active", "12345.67", "2026-03-01"),
  row(5, "Echo", "Kinshasa", "inactive", "75.00", "2026-02-11"),
];

/** `code` : lecture seule ; `city` : modifiable ET effaçable ; les autres : modifiables, non effaçables. */
export const COLUMNS: readonly GridColumn<Customer>[] = [
  { id: "code", header: "Code", type: "text", accessor: (r) => r.code, width: 110 },
  { id: "name", header: "Nom", type: "text", accessor: (r) => r.name, editable: true },
  { id: "city", header: "Ville", type: "text", accessor: (r) => r.city, editable: true, clearable: true },
  { id: "status", header: "Statut", type: "enum", accessor: (r) => r.status, options: STATUS, editable: true },
  { id: "limit", header: "Plafond", type: "amount", accessor: (r) => r.limit, currency: (r) => r.currency, editable: true },
  { id: "since", header: "Depuis", type: "date", accessor: (r) => r.since, editable: true },
];

export const getRowId = (r: Customer) => r.id;
export const getRowVersion = (r: Customer) => r.version;

export const ok = (...rowIds: string[]): CommitOutcome => rowIds.map((rowId) => ({ rowId, status: "ok" as const }));

/** `onCommit` factice : enregistre les appels et répond ce qu'on lui demande. */
export function fakeCommit(answer: (changes: readonly RowChange[]) => CommitOutcome | Promise<CommitOutcome> = (c) => ok(...c.map((x) => x.rowId))) {
  const calls: { changes: readonly RowChange[]; signal: AbortSignal }[] = [];
  const handler: CommitHandler = vi.fn<CommitHandler>((changes, signal) => {
    calls.push({ changes, signal });
    return Promise.resolve(answer(changes));
  });
  return { handler, calls };
}

/** Réponse qui ne vient jamais tant qu'on ne la libère pas (ou qu'on n'annule pas). */
export function deferred() {
  let release: (outcome: CommitOutcome) => void = () => undefined;
  const promise = new Promise<CommitOutcome>((resolve) => {
    release = resolve;
  });
  return { promise, release };
}
