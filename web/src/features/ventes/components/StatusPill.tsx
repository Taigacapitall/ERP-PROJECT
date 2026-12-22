import { cva } from "class-variance-authority";
import { useTranslation } from "react-i18next";

import { stateStyle, type PillState } from "../status";

const pill = cva("inline-flex items-center gap-1 whitespace-nowrap rounded-pilule border px-3 py-0.5 text-t-legende font-semibold", {
  variants: {
    variant: {
      solid: "border-accent-fond bg-accent-fond text-accent-texte",
      outline: "border-titre bg-surface text-titre",
      alert: "border-bordure-champ bg-bordure-champ text-accent-texte",
      dashed: "border-dashed border-titre bg-surface text-titre",
      muted: "border-bordure-champ bg-entete-tableau text-titre",
      struck: "border-bordure-champ bg-surface text-titre line-through",
    },
  },
});

export function StatusPill({ state }: { readonly state: PillState }) {
  const { t } = useTranslation();
  const style = stateStyle(state);
  return (
    <span className={pill({ variant: style.variant })} data-state={state}>
      {style.icon === "alert" && <span aria-hidden="true">{t("ventes.state.alertMark")}</span>}
      {t(style.labelKey)}
    </span>
  );
}
