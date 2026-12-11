import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";

import { LanguageSwitch } from "./LanguageSwitch";

/** Mise en page minimale, PC d'abord. La coquille (barres, navigation) est la brique E3. */
export function PageLayout({ children }: { readonly children: ReactNode }) {
  const { t } = useTranslation();
  return (
    <div className="mx-auto flex min-h-screen w-full max-w-7xl flex-col gap-5 p-6 max-md:p-3">
      <header className="flex flex-wrap items-center justify-between gap-4">
        <p className="font-titre text-t-h2 text-titre">{t("app.title")}</p>
        <LanguageSwitch />
      </header>
      <main className="flex flex-col gap-4">{children}</main>
    </div>
  );
}
