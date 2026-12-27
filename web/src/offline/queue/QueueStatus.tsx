// Liste simple avec compteur (Q-5) et avertissement de déconnexion (Q-6). L'écran complet viendra avec J3.
import { dependencyOf, type Operation } from "@vorpal/offline-core";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";

import { Button } from "@/components/ui/button";
import { FormDialog } from "@/features/ventes/components/FormDialog";
import { useSession } from "@/features/auth/session/context";
import { formatDateTime } from "@/lib/format";

import { Correction } from "./Correction";
import { codeKey } from "./fields";
import { useQueueService, useQueueSnapshot } from "./context";

const KINDS = { "customer.create": "customer", "payment.create": "payment", "invoice.draft": "invoice" } as const;

export function QueueStatus() {
  const { t, i18n } = useTranslation();
  const session = useSession();
  const service = useQueueService();
  const { operations, readable, sending, stopped, saved, leaving } = useQueueSnapshot();
  const [open, setOpen] = useState(false);
  const [confirming, setConfirming] = useState<string | null>(null);
  if (service === null || session.status !== "authenticated") return null;
  const userId = session.me.utilisateur.id;
  const companyId = session.me.entreprise?.id;
  const mine = operations.filter((item) => item.owner.userId === userId && item.owner.companyId === companyId);

  const state = (item: Operation): string => {
    if (item.status === "review") {
      const code = item.problem?.code ?? "";
      return t(codeKey(code), { code });
    }
    if (dependencyOf(item, operations) !== undefined) return t("queue.waitingCustomer");
    return item.attempts > 0 ? t("queue.retrying", { total: item.attempts }) : t("queue.pending");
  };

  return (
    <>
      {!readable && (
        <p role="alert" className="mx-3 text-t-corps font-semibold text-titre">
          {t("queue.format")}
        </p>
      )}
      {mine.length > 0 && (
        <div className="mx-3 flex flex-wrap items-center gap-3 py-1">
          <Button
            variant="contour"
            onClick={() => {
              setOpen(true);
            }}
          >
            {t("queue.counter", { total: mine.length })}
          </Button>
          {saved > 0 && (
            <p role="status" className="text-t-legende text-texte-secondaire">
              {t("queue.saved")}
            </p>
          )}
        </div>
      )}
      <Link to="/synchronisation" className="mx-3 text-t-legende underline">
        {t("queue.history.title")}
        {mine.some((item) => item.status === "review") &&
          ` · ${t("queue.history.count", { total: mine.filter((item) => item.status === "review").length })}`}
      </Link>
      {open && (
        <FormDialog
          title={t("queue.title")}
          description={t("queue.description")}
          onClose={() => {
            setOpen(false);
          }}
        >
          {stopped !== null && <p role="alert">{t(`queue.stopped.${stopped}`)}</p>}
          {mine.length === 0 && <p role="status">{t("queue.empty")}</p>}
          <ul className="flex flex-col gap-3">
            {mine.map((item) => (
              <li key={item.entityId} className="flex flex-col gap-1 rounded-champ border border-filet p-3">
                <p className="font-semibold text-titre">
                  {t(`queue.kind.${KINDS[item.kind]}`)}
                  {" · "}
                  {item.label}
                </p>
                <p className="text-t-legende text-texte-secondaire">
                  {formatDateTime(new Date(item.createdAt).toISOString(), i18n.language)}
                  {" · "}
                  {state(item)}
                </p>
                {item.status === "review" && <Correction operation={item} onSend={(body) => void service.correct(item.entityId, body)} />}
                <div className="flex flex-wrap gap-2">
                  {item.status === "review" && (
                    <Button variant="contour" onClick={() => void service.retry(item.entityId)}>
                      {t("queue.retry")}
                    </Button>
                  )}
                  <Button
                    variant="contour"
                    onClick={() => {
                      if (confirming !== item.entityId) setConfirming(item.entityId);
                      else void service.discard(item.entityId);
                    }}
                  >
                    {confirming === item.entityId ? t("queue.discardConfirm") : t("queue.discard")}
                  </Button>
                </div>
              </li>
            ))}
          </ul>
          <Button disabled={sending || mine.length === 0} onClick={() => void service.flush()}>
            {sending ? t("queue.sending") : t("queue.sendNow")}
          </Button>
        </FormDialog>
      )}
      {leaving !== null && (
        <FormDialog
          title={t("queue.leave.title")}
          description={t("queue.leave.body", { total: leaving })}
          onClose={() => {
            service.answerLeave(false);
          }}
        >
          <div className="flex justify-end gap-2">
            <Button
              variant="contour"
              onClick={() => {
                service.answerLeave(false);
              }}
            >
              {t("queue.leave.cancel")}
            </Button>
            <Button
              onClick={() => {
                service.answerLeave(true);
              }}
            >
              {t("queue.leave.confirm")}
            </Button>
          </div>
        </FormDialog>
      )}
    </>
  );
}
