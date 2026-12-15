import * as Dialog from "@radix-ui/react-dialog";
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { Outlet, useLocation, useMatches } from "react-router";

import { FormAlert } from "@/features/auth/components/FormAlert";
import { useSession } from "@/features/auth/session/context";

import type { ScreenDef, ScreenHandle } from "../screens";

import { CloseIcon, MenuIcon } from "./icons";
import type { ShellNotice } from "./notice";
import { SidebarContent } from "./SidebarContent";
import { TopBar } from "./TopBar";
import { useMediaQuery, WIDE_QUERY } from "./useMediaQuery";
import { useRevalidateOnReturn } from "./useRevalidateOnReturn";

const SKIP_TARGET = "#contenu";

function isScreenHandle(value: unknown): value is ScreenHandle {
  return typeof value === "object" && value !== null && "titleKey" in value;
}

/**
 * Coquille de l'application (E3) : barre latérale pilotée par le catalogue (tiroir sur écran étroit), barre
 * supérieure, zone de contenu. Le contenu est REMONTÉ à chaque changement d'entreprise (`key`) : aucun état local
 * de l'entreprise précédente ne survit. Toute route authentifiée passe par `RequireSession` avant d'arriver ici.
 */
export function AppShell({ screens }: { readonly screens: readonly ScreenDef[] }) {
  const { t } = useTranslation();
  const session = useSession();
  const location = useLocation();
  const matches = useMatches();
  const wide = useMediaQuery(WIDE_QUERY);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [notice, setNotice] = useState<ShellNotice | null>(null);
  const headingRef = useRef<HTMLHeadingElement>(null);
  const mainRef = useRef<HTMLElement>(null);
  const navigatedFromDrawer = useRef(false);
  const lastFocusKey = useRef<string | null>(null);
  useRevalidateOnReturn();

  const company = session.status === "authenticated" ? session.me.entreprise : null;
  const companyId = company?.id ?? "";
  const companySlug = company?.slug ?? "";
  const implemented = useMemo(() => new Set(screens.map((screen) => screen.path)), [screens]);
  const handle = matches.at(-1)?.handle;
  const title = isScreenHandle(handle) ? t(handle.titleKey) : t("app.title");
  const companyName = company?.nom ?? "";

  // Titre de l'onglet : « Écran · Entreprise · Produit », réécrit au changement de page, d'entreprise ou de langue.
  useEffect(() => {
    document.title = [title, companyName, t("app.title")].filter((part) => part !== "").join(" · ");
    return () => {
      document.title = t("app.title");
    };
  }, [title, companyName, t]);

  // Focus : à chaque changement de page ou d'entreprise (pas au premier affichage), sur le titre de la page.
  useEffect(() => {
    const key = `${companyId}|${location.pathname}`;
    if (lastFocusKey.current !== null && lastFocusKey.current !== key) {
      headingRef.current?.focus();
    }
    lastFocusKey.current = key;
  }, [companyId, location.pathname]);

  // Passer en écran large referme le tiroir (ajustement pendant le rendu, sans effet).
  const [wasWide, setWasWide] = useState(wide);
  if (wide !== wasWide) {
    setWasWide(wide);
    if (wide) {
      setDrawerOpen(false);
    }
  }

  if (company === null) {
    return null;
  }

  const menuTrigger: ReactNode = wide ? null : (
    <Dialog.Trigger asChild>
      <button
        type="button"
        aria-label={t("shell.nav.open")}
        className="inline-flex size-9 cursor-pointer items-center justify-center rounded-full border border-bordure-champ bg-surface text-titre"
      >
        <MenuIcon className="size-4" />
      </button>
    </Dialog.Trigger>
  );

  const content = (
    <div className="flex min-h-screen gap-4 px-4 max-lg:px-3">
      <a
        href={SKIP_TARGET}
        className="sr-only focus:not-sr-only focus:fixed focus:top-3 focus:left-3 focus:z-50 focus:rounded-pilule focus:bg-accent-fond focus:px-4 focus:py-2 focus:text-accent-texte"
        onClick={(event) => {
          event.preventDefault();
          mainRef.current?.focus();
        }}
      >
        {t("shell.skip")}
      </a>
      {wide && (
        <div className="sticky top-0 flex h-screen w-62.5 flex-none self-start py-4">
          <aside className="flex flex-1 flex-col overflow-y-auto rounded-carte bg-surface px-3 py-4 shadow-carte">
            <SidebarContent companySlug={companySlug} implemented={implemented} />
          </aside>
        </div>
      )}
      <div className="flex min-w-0 flex-1 flex-col gap-5 py-4 max-lg:py-3">
        <TopBar title={title} headingRef={headingRef} menuTrigger={menuTrigger} onFailure={setNotice} />
        {notice !== null && (
          <FormAlert reference={notice.error.reference}>
            <span className="block">{notice.title}</span>
            <span className="block font-normal">{notice.error.message}</span>
          </FormAlert>
        )}
        <main id="contenu" ref={mainRef} tabIndex={-1} className="flex flex-col gap-4 outline-none">
          <div key={companyId} className="flex flex-col gap-4">
            <Outlet />
          </div>
        </main>
      </div>
    </div>
  );

  if (wide) {
    return content;
  }
  return (
    <Dialog.Root open={drawerOpen} onOpenChange={setDrawerOpen}>
      {content}
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-40 bg-noir-vorpal/40" />
        <Dialog.Content
          aria-describedby={undefined}
          onCloseAutoFocus={(event) => {
            if (navigatedFromDrawer.current) {
              event.preventDefault(); // le focus va au titre de la nouvelle page, pas au bouton du menu
              navigatedFromDrawer.current = false;
            }
          }}
          className="fixed inset-y-0 left-0 z-50 flex w-70 max-w-[85vw] flex-col gap-2 overflow-y-auto bg-surface px-3 py-4 shadow-carte"
        >
          <Dialog.Title className="sr-only">{t("shell.nav.label")}</Dialog.Title>
          <Dialog.Close asChild>
            <button
              type="button"
              aria-label={t("shell.nav.close")}
              className="inline-flex size-9 cursor-pointer items-center justify-center self-end rounded-full text-titre hover:bg-entete-tableau"
            >
              <CloseIcon className="size-4" />
            </button>
          </Dialog.Close>
          <SidebarContent
            companySlug={companySlug}
            implemented={implemented}
            onNavigate={() => {
              navigatedFromDrawer.current = true;
              setDrawerOpen(false);
            }}
          />
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
