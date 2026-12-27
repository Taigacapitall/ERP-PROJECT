// J3 : journal des opérations hors ligne de ce compte, dans cette entreprise, la plus récente en tête.
import { useTranslation } from "react-i18next";

import { useSession } from "@/features/auth/session/context";
import { formatDateTime } from "@/lib/format";

import { useQueueSnapshot } from "./context";
import { codeKey, fields } from "./fields";

const KINDS = { "customer.create": "customer", "payment.create": "payment", "invoice.draft": "invoice" } as const;

export function SyncHistory() {
  const { t, i18n } = useTranslation();
  const session = useSession();
  const { history, operations } = useQueueSnapshot();
  if (session.status !== "authenticated") return null;
  const mine = (item: { owner: { userId: string; companyId: string } }) =>
    item.owner.userId === session.me.utilisateur.id && item.owner.companyId === session.me.entreprise?.id;
  const entries = history.filter(mine).reverse();
  return (
    <section className="flex flex-col gap-3 p-3">
      <h1 className="font-semibold text-titre">{t("queue.history.title")}</h1>
      {operations.some((item) => mine(item) && item.status === "review") && <p role="alert">{t("queue.history.serverWins")}</p>}
      {entries.length === 0 && <p role="status">{t("queue.history.empty")}</p>}
      <ul className="flex flex-col gap-2">
        {entries.map((entry, index) => (
          <li key={`${entry.entityId}-${String(entries.length - index)}`} className="rounded-champ border border-filet p-3">
            <p className="font-semibold text-titre">
              {t(`queue.kind.${KINDS[entry.kind]}`)} · {entry.label}
            </p>
            <p className="text-t-legende text-texte-secondaire">
              {formatDateTime(new Date(entry.at).toISOString(), i18n.language)} · {t(`queue.history.event.${entry.event}`)}
              {entry.code === undefined ? "" : ` · ${t(codeKey(entry.code), { code: entry.code })}`}
            </p>
            {entry.body !== undefined && (
              <details className="text-t-legende">
                <summary>{t("queue.history.entry")}</summary>
                {fields(entry.body).map(([path, text]) => (
                  <p key={path}>
                    {path} : {text}
                  </p>
                ))}
              </details>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}
