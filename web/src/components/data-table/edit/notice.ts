// Ce que la zone d'état affiche (E7c) : refus, résultat, information. Types seulement.
import type { KeyboardEvent } from "react";

import type { Report } from "./commit";
import type { PasteIssue } from "./paste";
import type { EditCode } from "./types";

export type InfoId = "editing_disabled" | "busy" | "nothing_to_change" | "aborted" | "saved" | "sending";

export type Notice =
  | { readonly kind: "error"; readonly code: EditCode }
  | { readonly kind: "info"; readonly id: InfoId }
  | { readonly kind: "copied"; readonly cells: number }
  | { readonly kind: "selected"; readonly cells: number }
  /** Collage ou effacement refusé sur la forme : RIEN n'a été écrit. `code` seul = échec global. */
  | {
      readonly kind: "refused";
      readonly operation: "paste" | "clear";
      readonly code: EditCode | null;
      readonly issues: readonly PasteIssue[];
      readonly issueCount: number;
    }
  /** Réponse de l'écran, ligne par ligne. `rowNumbers` : numéro affiché (à partir de 1) de chaque identifiant. */
  | { readonly kind: "report"; readonly report: Report; readonly rowNumbers: ReadonlyMap<string, number> };

/** Problème affiché sur l'éditeur ouvert (relié par `aria-describedby`). */
export type EditProblem =
  | { readonly kind: "form"; readonly code: EditCode }
  | { readonly kind: "stale" }
  | { readonly kind: "rejected"; readonly message: string }
  | { readonly kind: "network" }
  | { readonly kind: "unknown" };

/** Ce que reçoit la ligne en cours d'édition. */
export interface EditView {
  readonly column: number;
  readonly draft: string;
  readonly sending: boolean;
  readonly problem: EditProblem | null;
  readonly describedBy: string | null;
}

export interface EditorHandlers {
  readonly onChange: (text: string) => void;
  readonly onKeyDown: (event: KeyboardEvent<HTMLElement>) => void;
  readonly onBlur: () => void;
}
