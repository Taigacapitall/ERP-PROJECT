import { useTranslation } from "react-i18next";
import { NavLink } from "react-router";

import { translateError } from "@/i18n/apiErrors";
import { pickLabel } from "@/lib/labels";
import { cn } from "@/lib/utils";
import { useSession } from "@/features/auth/session/context";
import { PATHS } from "@/features/auth/session/state";
import { IMPORT_PATHS } from "@/features/imports/paths";

import { displayableModules, useNavigation } from "../navigation/useNavigation";

import { HomeIcon } from "./icons";

const ITEM = cn(
  "flex min-h-9 items-center gap-3 rounded-pilule px-3 text-t-corps text-texte transition-colors hover:bg-entete-tableau aria-[current=page]:bg-accent-fond aria-[current=page]:text-accent-texte",
);

/**
 * Liste de navigation : l'entrée « Accueil » (qui existe toujours) puis les modules du catalogue, tels que le
 * serveur les autorise ET que le registre des écrans les implémente. Pendant le chargement ou en cas d'erreur,
 * « Accueil » reste visible : la panne de la navigation ne coupe pas l'accès à l'application.
 */
export function NavList({
  companySlug,
  implemented,
  onNavigate,
}: {
  readonly companySlug: string;
  readonly implemented: ReadonlySet<string>;
  readonly onNavigate?: () => void;
}) {
  const { t, i18n } = useTranslation();
  const navigation = useNavigation(companySlug);
  const session = useSession();
  // H4 : l'import appartient à la Plateforme, il n'est pas dans le catalogue des modules. Le droit vient de la session.
  const canImport =
    session.status === "authenticated" &&
    session.me.permissions.includes("plateforme.import") &&
    implemented.has(IMPORT_PATHS.home);
  const modules = navigation.data === undefined ? [] : displayableModules(navigation.data, implemented);
  return (
    <div className="flex flex-col gap-3">
      <ul className="flex flex-col gap-1">
        <li>
          <NavLink to={PATHS.home} end className={ITEM} onClick={onNavigate}>
            <HomeIcon className="size-4 shrink-0 text-icone" />
            <span>{t("shell.nav.home")}</span>
          </NavLink>
        </li>
        {modules.map((module) => (
          <li key={module.id}>
            <p className="px-3 pt-2 pb-1 text-t-sous-titre uppercase text-legende">
              {pickLabel(module.label, i18n.resolvedLanguage)}
            </p>
            <ul className="flex flex-col gap-1">
              {module.items.map((item) => (
                <li key={item.route}>
                  <NavLink to={item.route} className={cn(ITEM, "pl-6")} onClick={onNavigate}>
                    <span>{pickLabel(item.label, i18n.resolvedLanguage)}</span>
                  </NavLink>
                </li>
              ))}
            </ul>
          </li>
        ))}
        {canImport && (
          <li className="pt-2">
            <NavLink to={IMPORT_PATHS.home} className={ITEM} onClick={onNavigate}>
              <span>{t("imports.title")}</span>
            </NavLink>
          </li>
        )}
      </ul>
      {navigation.isPending && (
        <p role="status" className="px-3 text-t-legende text-legende">
          {t("shell.nav.loading")}
        </p>
      )}
      {navigation.isError && (
        <div role="alert" className="flex flex-col items-start gap-2 px-3">
          <p className="text-t-tableau">{t("shell.nav.failed")}</p>
          <p className="text-t-legende text-legende">{translateError(navigation.error, t).message}</p>
          <button
            type="button"
            className="min-h-9 cursor-pointer rounded-pilule border border-titre px-4 text-t-tableau font-semibold text-titre hover:bg-entete-tableau"
            onClick={() => void navigation.refetch()}
          >
            {t("shell.nav.retry")}
          </button>
        </div>
      )}
    </div>
  );
}
