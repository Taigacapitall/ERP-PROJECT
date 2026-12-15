import { useTranslation } from "react-i18next";

import { LanguageSwitch } from "@/components/LanguageSwitch";
import logo from "@/assets/logo-noir.png";

import { NavList } from "./NavList";

/** Contenu de la barre latérale : marque, navigation pilotée par le catalogue, langue. Sert aussi dans le tiroir. */
export function SidebarContent({
  companySlug,
  implemented,
  onNavigate,
}: {
  readonly companySlug: string;
  readonly implemented: ReadonlySet<string>;
  readonly onNavigate?: () => void;
}) {
  const { t } = useTranslation();
  return (
    <div className="flex min-h-0 flex-1 flex-col gap-4">
      <div className="flex items-center gap-2 px-2 pb-2">
        <img src={logo} alt={t("auth.brand")} className="h-5.5 w-auto" />
        <span className="text-t-tableau font-semibold text-titre">{t("shell.brand")}</span>
      </div>
      <nav aria-label={t("shell.nav.label")}>
        <NavList companySlug={companySlug} implemented={implemented} {...(onNavigate === undefined ? {} : { onNavigate })} />
      </nav>
      <div className="mt-auto px-2 pt-4">
        <LanguageSwitch />
      </div>
    </div>
  );
}
