import { useTranslation } from "react-i18next";

import { LANGUAGES } from "@/i18n";
import { cn } from "@/lib/utils";

/** `tone="sombre"` : écrans sombres (mêmes jetons, rôles inversés par le thème). */
export function LanguageSwitch({ tone = "clair" }: { readonly tone?: "clair" | "sombre" }) {
  const { t, i18n } = useTranslation();
  return (
    <div role="group" aria-label={t("language.label")} className="flex gap-2">
      {LANGUAGES.map((language) => {
        const selected = i18n.resolvedLanguage === language;
        return (
          <button
            key={language}
            type="button"
            lang={language}
            aria-pressed={selected}
            onClick={() => void i18n.changeLanguage(language)}
            className={cn(
              "min-h-9 cursor-pointer rounded-pilule border border-bordure-champ px-4 text-t-tableau font-semibold transition-colors",
              selected
                ? "border-selection-fond bg-selection-fond text-selection-texte"
                : tone === "sombre"
                  ? "bg-transparent text-texte hover:bg-surface"
                  : "bg-surface text-titre hover:bg-entete-tableau",
            )}
          >
            {t(`language.${language}`)}
          </button>
        );
      })}
    </div>
  );
}
