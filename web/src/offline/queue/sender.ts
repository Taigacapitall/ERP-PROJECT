// Envoi d'UNE opération : les trois seules routes d'écriture de la file, et la lecture par identifiant (Q-3).
import type { Operation, OperationProblem, SendResult } from "@vorpal/offline-core";

import type { ApiClient } from "@/api/client";
import { ApiProblem } from "@/api/problem";
import {
  createCustomer,
  createDraftInvoice,
  createPayment,
  getCustomer,
  getInvoice,
  type CustomerDraft,
  type InvoiceDraft,
  type PaymentDraft,
  type WriteResult,
} from "@/features/ventes/api";

const TIMEOUT_MS = 30_000;
/** Refus qui ne tiennent pas à l'opération : la file attend, rien n'est marqué « à revoir ». */
const BLOCKED = new Set([
  "company_suspended",
  "company_archived",
  "company_not_active",
  "company_required",
  "company_forbidden",
  "subscription_read_only",
  "support_read_only",
  "password_change_required",
]);

async function exists(api: ApiClient, operation: Operation): Promise<boolean> {
  const id = operation.entityId;
  try {
    if (operation.kind === "customer.create") await getCustomer(api, id);
    else if (operation.kind === "invoice.draft") await getInvoice(api, id);
    else await api.http.GET("/api/v1/payments/{payment_id}", { params: { path: { payment_id: id } } });
    return true;
  } catch (error) {
    // 404 : pas reçue. 403 (droit de lecture retiré) : le refus d'identifiant du serveur protège encore.
    if (error instanceof ApiProblem && (error.status === 404 || error.status === 403)) return false;
    throw error;
  }
}

function post(api: ApiClient, operation: Operation): Promise<WriteResult<unknown>> {
  const args = { id: operation.entityId, idempotencyKey: operation.idempotencyKey };
  switch (operation.kind) {
    case "customer.create":
      return createCustomer(api, { ...args, payload: operation.body as unknown as CustomerDraft });
    case "invoice.draft":
      return createDraftInvoice(api, { ...args, payload: operation.body as unknown as InvoiceDraft });
    case "payment.create":
      return createPayment(api, { ...args, payload: operation.body as unknown as PaymentDraft });
  }
}

export function classify(error: ApiProblem): SendResult {
  const problem: OperationProblem = { status: error.status, code: error.code };
  if (error.status === 401 || error.code === "csrf_failed") return { type: "pause", reason: "auth" };
  if (BLOCKED.has(error.code)) return { type: "pause", reason: "blocked" };
  const transient =
    error.status === 0 || error.status >= 500 || error.status === 408 || error.status === 429 || error.code === "idempotency_in_progress";
  if (!transient) return { type: "refused", problem };
  return { type: "retry", problem, ...(error.retryAfter === null ? {} : { retryAfterMs: error.retryAfter * 1000 }) };
}

/** Une requête sans réponse ne doit pas retenir la file. */
function bounded<T>(task: Promise<T>): Promise<T> {
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => {
      reject(new ApiProblem(0, "network_error"));
    }, TIMEOUT_MS);
    task.then(resolve, reject).finally(() => {
      clearTimeout(timer);
    });
  });
}

/** `stillValid` : la session vérifiée avant le lot est toujours celle qui enverra (même jeton, même compte). */
export function createSender(api: ApiClient, stillValid: () => boolean) {
  const attempt = async (operation: Operation): Promise<SendResult> => {
    if (!stillValid()) return { type: "pause", reason: "auth" };
    // J3b-2 : après une correction, on envoie toujours (le rejeu de la même clé rend la réponse d'origine).
    if (!operation.corrected && operation.sent && (await exists(api, operation))) return { type: "done" };
    if (!stillValid()) return { type: "pause", reason: "auth" };
    const result = await post(api, operation);
    if (result.ok) return { type: "done" };
    const outcome = classify(result.problem);
    // Après 24 h la clé a expiré : un paiement déjà reçu peut être refusé pour un motif métier. On vérifie.
    if (outcome.type === "refused" && (await exists(api, operation))) {
      // Trouver l'élément ne prouve pas que LA CORRECTION a été appliquée : la personne doit comparer.
      return operation.corrected ? { type: "refused", problem: { status: outcome.problem.status, code: "already_on_server" } } : { type: "done" };
    }
    return outcome;
  };
  return async (operation: Operation): Promise<SendResult> => {
    try {
      return await bounded(attempt(operation));
    } catch (error) {
      if (error instanceof ApiProblem) return classify(error);
      return { type: "retry", problem: { status: 0, code: "network_error" } };
    }
  };
}
