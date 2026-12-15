import { useQueryClient } from "@tanstack/react-query";
import * as DropdownMenu from "@radix-ui/react-dropdown-menu";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { useNavigate } from "react-router";

import { cn } from "@/lib/utils";
import { useApi } from "@/app/api-context";
import { translateError } from "@/i18n/apiErrors";
import { selectCompany } from "@/features/auth/session/actions";
import { useSession } from "@/features/auth/session/context";
import { PATHS } from "@/features/auth/session/state";

import type { NoticeSetter } from "./notice";
import { CheckIcon, ChevronDownIcon } from "./icons";

const PILL = cn(
  "inline-flex min-h-9 max-w-full items-center justify-between gap-2 rounded-pilule border border-bordure-champ bg-surface px-4 text-t-tableau font-semibold text-titre",
);
const MENU = cn(
  "z-50 min-w-64 max-w-[90vw] rounded-carte border border-filet bg-surface p-1 shadow-carte",
);
const ENTRY = cn(
  "flex min-h-9 cursor-pointer items-center gap-2 rounded-champ px-3 text-t-tableau text-texte outline-none data-[highlighted]:bg-entete-tableau data-[disabled]:cursor-not-allowed data-[disabled]:text-legende",
);

const ALIGN_END = "end";
const STATUSES = new Set(["active", "en_attente_validation", "suspendue", "archivee"]);

/**
 * Entreprise courante et changement d'entreprise. Une seule entreprise : simple libellé (rien à choisir). Plusieurs :
 * menu à choix unique ; seules les entreprises actives sont proposées comme choix. Le changement passe par
 * `selectCompany` : aucun état de l'entreprise précédente ne survit, puis retour à l'accueil.
 */
export function CompanySwitcher({
  onFailure,
}: {
  readonly onFailure: NoticeSetter;
}) {
  const { t } = useTranslation();
  const api = useApi();
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const session = useSession();
  const [pending, setPending] = useState(false);
  if (session.status !== "authenticated" || session.me.entreprise === null) {
    return null;
  }
  const current = session.me.entreprise;
  const companies = session.me.entreprises;
  const label = t("shell.company.label", { name: current.nom });

  const choose = async (slug: string) => {
    if (slug === current.slug || pending) {
      return;
    }
    setPending(true);
    onFailure(null);
    try {
      await selectCompany(queryClient, api, slug);
      void navigate(PATHS.home, { replace: true });
    } catch (error) {
      onFailure({ title: t("shell.company.failed"), error: translateError(error, t) });
    } finally {
      setPending(false);
    }
  };

  const dot = <span aria-hidden="true" className="size-2 shrink-0 rounded-full bg-current" />;
  if (companies.length <= 1) {
    return (
      <span className={PILL} title={current.nom} role="group" aria-label={label}>
        <span className="flex min-w-0 items-center gap-2">
          {dot}
          <span className="truncate">{current.nom}</span>
        </span>
      </span>
    );
  }
  return (
    <>
      <DropdownMenu.Root>
        <DropdownMenu.Trigger asChild>
          <button type="button" className={cn(PILL, "w-69 cursor-pointer disabled:opacity-50")} aria-label={label} disabled={pending}>
            <span className="flex min-w-0 items-center gap-2">
              {dot}
              <span className="truncate">{current.nom}</span>
            </span>
            <ChevronDownIcon />
          </button>
        </DropdownMenu.Trigger>
        <DropdownMenu.Portal>
          <DropdownMenu.Content align={ALIGN_END} sideOffset={6} className={MENU}>
            <DropdownMenu.RadioGroup value={current.slug} onValueChange={(slug) => void choose(slug)}>
              {companies.map((company) => (
                <DropdownMenu.RadioItem
                  key={company.slug}
                  value={company.slug}
                  disabled={company.statut !== "active"}
                  className={ENTRY}
                >
                  <span className="flex size-4 shrink-0 items-center justify-center">
                    <DropdownMenu.ItemIndicator>
                      <CheckIcon />
                    </DropdownMenu.ItemIndicator>
                  </span>
                  <span className="flex min-w-0 flex-col">
                    <span className="truncate font-semibold">{company.nom}</span>
                    {company.statut !== "active" && (
                      <span className="text-t-legende">
                        {STATUSES.has(company.statut)
                          ? t(`auth.company.status.${company.statut as "active"}`)
                          : company.statut}
                      </span>
                    )}
                  </span>
                </DropdownMenu.RadioItem>
              ))}
            </DropdownMenu.RadioGroup>
          </DropdownMenu.Content>
        </DropdownMenu.Portal>
      </DropdownMenu.Root>
      <span role="status" className="sr-only">
        {pending ? t("shell.company.switching") : ""}
      </span>
    </>
  );
}
