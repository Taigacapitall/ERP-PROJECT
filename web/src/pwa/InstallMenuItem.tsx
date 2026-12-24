import * as DropdownMenu from "@radix-ui/react-dropdown-menu";
import { useState, useSyncExternalStore } from "react";
import { useTranslation } from "react-i18next";

import { cn } from "@/lib/utils";

import { installHint, isStandalone } from "./platform";
import { getPwaState, promptInstall, subscribePwa } from "./store";

const ITEM = cn(
  "flex min-h-9 cursor-pointer items-center gap-2 rounded-champ px-3 text-t-tableau text-texte outline-none data-[highlighted]:bg-entete-tableau",
);

/** « Installer l'application » : fenêtre du navigateur s'il la propose, sinon la marche à suivre. */
export function InstallMenuItem() {
  const { t } = useTranslation();
  const { installPrompt, installed } = useSyncExternalStore(subscribePwa, getPwaState, getPwaState);
  const [help, setHelp] = useState(false);
  if (installed || isStandalone()) {
    return null;
  }
  return (
    <>
      <DropdownMenu.Item
        className={ITEM}
        onSelect={(event) => {
          if (installPrompt !== null) {
            void promptInstall();
            return;
          }
          event.preventDefault(); // le menu reste ouvert sur les consignes
          setHelp(true);
        }}
      >
        {t("pwa.install.action")}
      </DropdownMenu.Item>
      {help && installPrompt === null && (
        <p role="status" className="max-w-60 px-3 py-2 text-t-legende text-texte-secondaire">
          {t(`pwa.install.${installHint(navigator.userAgent, navigator.maxTouchPoints)}`)}
        </p>
      )}
    </>
  );
}
