import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";

import logo from "@/assets/logo-blanc.png";
import { LanguageSwitch } from "@/components/LanguageSwitch";

/**
 * Écran sombre des maquettes (04) : fond noir, cercles décoratifs, grand titre translucide, carte de verre.
 * Les écrans secondaires (second facteur, entreprise, mot de passe) réutilisent la même carte.
 */
export function AuthLayout({ children }: { readonly children: ReactNode }) {
  const { t } = useTranslation();
  return (
    <div
      data-theme="sombre"
      className="relative flex min-h-screen flex-col items-center overflow-hidden bg-fond text-texte"
    >
      <div aria-hidden="true" className="pointer-events-none absolute -top-40 -left-40 size-120 rounded-full bg-surface" />
      <div aria-hidden="true" className="pointer-events-none absolute -right-32 bottom-0 size-96 rounded-full bg-surface" />
      <header className="relative z-10 flex w-full max-w-5xl items-center justify-between p-8 max-md:p-4">
        <img src={logo} alt={t("auth.brand")} className="h-9 w-auto" />
        <LanguageSwitch tone="sombre" />
      </header>
      <main className="relative z-10 flex w-full max-w-xl flex-1 flex-col px-4 pb-16">
        <p
          aria-hidden="true"
          className="titre-geant pointer-events-none -mb-8 select-none text-center text-texte opacity-20 max-md:hidden"
        >
          {t("auth.login.welcome")}
        </p>
        {children}
      </main>
    </div>
  );
}
