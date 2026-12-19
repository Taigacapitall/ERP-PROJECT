// Envoi à l'écran et lecture de sa réponse. Jamais de succès présumé : une ligne sans réponse est « inconnue ».
import type { CommitHandler, RowChange, RowOutcome } from "./types";

export type RowStatus = RowOutcome["status"] | "unknown" | "aborted";

export interface RowReport {
  readonly rowId: string;
  readonly status: RowStatus;
  /** Message déjà traduit par l'écran (refus de règle). */
  readonly message?: string;
  readonly columnId?: string;
}

export interface Counts {
  readonly ok: number;
  readonly stale: number;
  readonly rejected: number;
  readonly network: number;
  readonly unknown: number;
  readonly aborted: number;
}

export interface Report {
  readonly rows: readonly RowReport[];
  readonly counts: Counts;
}

const EMPTY: Counts = { ok: 0, stale: 0, rejected: 0, network: 0, unknown: 0, aborted: 0 };

const isAbort = (error: unknown) => error instanceof DOMException && error.name === "AbortError";

function summarize(rows: readonly RowReport[]): Report {
  const counts = rows.reduce<Counts>((sum, row) => ({ ...sum, [row.status]: sum[row.status] + 1 }), EMPTY);
  return { rows, counts };
}

/** Tout est confirmé par l'écran. */
export const allOk = ({ counts, rows }: Report): boolean => counts.ok === rows.length;

/** Lignes NON confirmées : jamais présentées comme un succès. */
export const failures = ({ rows }: Report): readonly RowReport[] => rows.filter((row) => row.status !== "ok");

/** Appelle l'écran et en tire un rapport par ligne envoyée (dans l'ordre d'envoi). Ne lève jamais. */
export async function runCommit(handler: CommitHandler, changes: readonly RowChange[], signal: AbortSignal): Promise<Report> {
  let answers: readonly RowOutcome[];
  try {
    answers = await handler(changes, signal);
  } catch (error) {
    const status: RowStatus = signal.aborted || isAbort(error) ? "aborted" : "network";
    return summarize(changes.map(({ rowId }) => ({ rowId, status })));
  }
  const byRow = new Map<string, RowOutcome>();
  for (const answer of answers) if (!byRow.has(answer.rowId)) byRow.set(answer.rowId, answer);
  return summarize(
    changes.map(({ rowId }): RowReport => {
      const answer = byRow.get(rowId);
      // Annulé par l'utilisateur et sans réponse : « annulé » (à vérifier), pas « inconnu ». Une réponse reçue fait foi.
      if (answer === undefined) return { rowId, status: signal.aborted ? "aborted" : "unknown" };
      if (answer.status !== "rejected") return { rowId, status: answer.status };
      return { rowId, status: "rejected", message: answer.message, ...(answer.columnId === undefined ? {} : { columnId: answer.columnId }) };
    }),
  );
}
