// J3/J3b : opérations à revoir (saisie à côté du serveur), puis journal de ce compte dans cette entreprise.
import { dependencyOf, type Operation } from "@vorpal/offline-core";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { useSession } from "@/features/auth/session/context";
import { formatDateTime } from "@/lib/format";

import { useQueueSnapshot } from "./context";
import { codeMessage, fieldLabel, fields, ownedBy } from "./fields";
import { Outcome, ReviewActions, type Asked } from "./ReviewActions";
import { ServerState } from "./ServerState";

const KINDS = { "customer.create": "customer", "payment.create": "payment", "invoice.draft": "invoice" } as const;

function Entry({ body }: { readonly body: Operation["body"] }) {
  const { t } = useTranslation();
  return (
    <dl>
      {fields(body).map(([path, text]) => (
        <div key={path} className="flex flex-wrap gap-x-2">
          <dt className="text-texte-secondaire">{fieldLabel(path, t)}</dt>
          <dd className="break-all">{text}</dd>
        </div>
      ))}
    </dl>
  );
}

export function SyncHistory() {
  const { t, i18n } = useTranslation();
  const session = useSession();
  const { history, operations, readable, stopped } = useQueueSnapshot();
  const [asked, setAsked] = useState<Asked | null>(null);
  if (session.status !== "authenticated") return null;
  const company = session.me.entreprise;
  const mine = ownedBy(company ? { userId: session.me.utilisateur.id, companyId: company.id } : null);
  const blockedByRefusal = (item: Operation) => dependencyOf(item, operations)?.status === "review";
  const review = operations.filter((item) => mine(item) && (item.status === "review" || blockedByRefusal(item)));
  const entries = history.filter(mine).reverse();
  return (
    <section className="flex flex-col gap-3 p-3">
      <h1 className="font-semibold text-titre">{t("queue.history.title")}</h1>
      {!readable && <p role="alert">{t("queue.format")}</p>}
      {stopped !== null && <p role="alert">{t(`queue.stopped.${stopped}`)}</p>}
      <Outcome asked={asked} />
      {review.length > 0 && (
        <>
          <h2 className="font-semibold text-titre">{t("queue.review_title")}</h2>
          <p role="alert">{t("queue.history.serverWins")}</p>
          <ul className="flex flex-col gap-3">
            {review.map((item) => (
              <li key={item.entityId} aria-label={item.label} className="flex flex-col gap-2 rounded-champ border border-filet p-3">
                <p className="font-semibold text-titre">
                  {t(`queue.kind.${KINDS[item.kind]}`)} · {item.label}
                </p>
                <p>{item.status === "review" ? codeMessage(item.problem?.code ?? "", t) : t("queue.blocked")}</p>
                <div className="grid gap-3 md:grid-cols-2">
                  <div className="flex flex-col gap-2">
                    <h3 className="font-semibold text-titre">{t("queue.yours")}</h3>
                    <Entry body={item.body} />
                  </div>
                  <ServerState operation={item} />
                </div>
                <ReviewActions operation={item} onAsked={setAsked} />
              </li>
            ))}
          </ul>
        </>
      )}
      <h2 className="font-semibold text-titre">{t("queue.journal")}</h2>
      {entries.length === 0 && <p role="status">{t("queue.history.empty")}</p>}
      <ul aria-label={t("queue.journal")} className="flex flex-col gap-2">
        {entries.map((entry, index) => (
          <li key={`${entry.entityId}-${String(entries.length - index)}`} className="rounded-champ border border-filet p-3">
            <p className="font-semibold text-titre">
              {t(`queue.kind.${KINDS[entry.kind]}`)} · {entry.label}
            </p>
            <p className="text-t-legende text-texte-secondaire">
              {formatDateTime(new Date(entry.at).toISOString(), i18n.language)} · {t(`queue.history.event.${entry.event}`)}
              {entry.code === undefined ? "" : ` · ${codeMessage(entry.code, t)}`}
            </p>
            {entry.body !== undefined && (
              <details className="text-t-legende">
                <summary>{t("queue.history.entry")}</summary>
                <Entry body={entry.body} />
              </details>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}
