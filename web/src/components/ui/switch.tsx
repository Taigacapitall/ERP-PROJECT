import { useTranslation } from "react-i18next";

import { cn } from "@/lib/utils";

/** Interrupteur : la position ET le mot « Activé / Désactivé » disent l'état. */
export function Switch({
  label,
  checked,
  disabled = false,
  onChange,
}: {
  readonly label: string;
  readonly checked: boolean;
  readonly disabled?: boolean;
  readonly onChange: (checked: boolean) => void;
}) {
  const { t } = useTranslation();
  return (
    <div className="flex items-center gap-3">
      <button
        type="button"
        role="switch"
        aria-checked={checked}
        aria-label={label}
        disabled={disabled}
        onClick={() => {
          onChange(!checked);
        }}
        className={cn(
          "flex h-6 w-11 shrink-0 cursor-pointer items-center rounded-pilule border border-titre px-0.5 transition-colors disabled:cursor-not-allowed disabled:opacity-50",
          checked ? "justify-end bg-accent-fond" : "justify-start bg-surface",
        )}
      >
        <span className={cn("size-4 rounded-full", checked ? "bg-accent-texte" : "bg-titre")} />
      </button>
      <span className="text-t-corps text-texte">{label}</span>
      <span aria-hidden="true" className="text-t-legende text-texte-secondaire">
        {checked ? t("ds.switch.on") : t("ds.switch.off")}
      </span>
    </div>
  );
}
