import { useTranslation } from "react-i18next";

import { cn } from "@/lib/utils";

export type Tone = "success" | "error" | "warning" | "pending";

/** Chaque état a son style de bordure, son repère et son mot : jamais la couleur seule. */
const BOX = {
  success: cn("border-accent-fond bg-accent-fond text-accent-texte"),
  error: cn("border-2 border-titre bg-surface text-titre"),
  warning: cn("border-bordure-champ bg-entete-tableau text-titre"),
  pending: cn("border-dashed border-titre bg-surface text-titre"),
} as const;

const MARK = { success: "✓", error: "✕", warning: "!", pending: "…" } as const;

export function Notification({ tone, message }: { readonly tone: Tone; readonly message: string }) {
  const { t } = useTranslation();
  return (
    <div
      role={tone === "error" ? "alert" : "status"}
      data-tone={tone}
      className={cn("flex items-start gap-2 rounded-champ border px-4 py-2 text-t-corps", BOX[tone])}
    >
      <span aria-hidden="true">{MARK[tone]}</span>
      <p>
        <strong>{t(`ds.tone.${tone}`)}</strong> <span>{message}</span>
      </p>
    </div>
  );
}
