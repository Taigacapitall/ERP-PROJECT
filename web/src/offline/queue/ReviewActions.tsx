// Actions sur une opération refusée ou bloquée, et message sur ce qu'elles sont devenues (dialogue et écran).
import type { Operation, ReviveResult } from "@vorpal/offline-core";
import { useCallback, useState } from "react";
import { useTranslation } from "react-i18next";

import { Button } from "@/components/ui/button";

import { useQueueService, useQueueSnapshot } from "./context";
import { Correction } from "./Correction";

/** Corriger ou réessayer n'y changerait rien. */
const DEAD_ENDS = new Set(["already_on_server", "dependency_removed"]);

export interface Asked {
  readonly entityId: string;
  readonly result: ReviveResult | "forbidden";
}

/** L'issue est relue dans la file : rien n'est annoncé « appliqué » sans un envoi confirmé. */
export function Outcome({ asked }: { readonly asked: Asked | null }) {
  const { t } = useTranslation();
  const { operations, history } = useQueueSnapshot();
  // Le message reçoit le focus : la carte ou le bouton d'origine a pu disparaître (clavier).
  const focus = useCallback((node: HTMLParagraphElement | null) => node?.focus(), []);
  if (asked === null) return null;
  const item = operations.find((operation) => operation.entityId === asked.entityId);
  const last = history.filter((entry) => entry.entityId === asked.entityId).at(-1);
  let key: "applied" | "waiting" | "refused" | "stale" | "failed";
  if (asked.result === "stale") key = "stale";
  else if (asked.result !== "ok") key = "failed";
  else if (item?.status === "review") key = "refused";
  else if (item !== undefined) key = "waiting";
  else if (last?.event === "sent") key = "applied";
  else key = "stale";
  return (
    <p ref={focus} tabIndex={-1} role="status" className="font-semibold text-titre">
      {t(`queue.outcome.${key}`)}
    </p>
  );
}

export function ReviewActions({ operation, onAsked }: { readonly operation: Operation; readonly onAsked: (asked: Asked) => void }) {
  const { t } = useTranslation();
  const service = useQueueService();
  const [confirming, setConfirming] = useState(false);
  if (service === null) return null;
  const id = operation.entityId;
  const fixable = operation.status === "review" && !DEAD_ENDS.has(operation.problem?.code ?? "");
  return (
    <>
      {fixable && (
        <Correction
          key={operation.idempotencyKey}
          operation={operation}
          onSend={(body) => void service.correct(id, body).then((result) => { onAsked({ entityId: id, result }); })}
        />
      )}
      <div className="flex flex-wrap gap-2">
        {fixable && (
          <Button variant="contour" onClick={() => void service.retry(id).then((result) => { onAsked({ entityId: id, result }); })}>
            {t("queue.retry")}
          </Button>
        )}
        <Button
          variant="contour"
          onClick={() => {
            if (confirming) void service.discard(id);
            else setConfirming(true);
          }}
        >
          {confirming ? t("queue.discardConfirm") : t("queue.discard")}
        </Button>
      </div>
    </>
  );
}
