import { useQueryClient } from "@tanstack/react-query";
import * as DropdownMenu from "@radix-ui/react-dropdown-menu";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { cn } from "@/lib/utils";
import { useApi } from "@/app/api-context";
import { translateError } from "@/i18n/apiErrors";
import { signOut } from "@/features/auth/session/actions";
import { useSession } from "@/features/auth/session/context";
import { useQueueService } from "@/offline/queue/context";
import { initialsOf } from "@/lib/initials";
import { InstallMenuItem } from "@/pwa/InstallMenuItem";

import type { NoticeSetter } from "./notice";
import { PersonIcon, SignOutIcon } from "./icons";
import { roleLabel } from "./role";

const ALIGN_END = "end";
const MENU = cn(
  "z-50 min-w-60 max-w-[90vw] rounded-carte border border-filet bg-surface p-1 shadow-carte",
);

/** Profil : initiales (ou icône neutre), identité, rôle TRADUIT (jamais le code brut) et déconnexion. */
export function ProfileMenu({
  onFailure,
}: {
  readonly onFailure: NoticeSetter;
}) {
  const { t } = useTranslation();
  const api = useApi();
  const queryClient = useQueryClient();
  const session = useSession();
  const queue = useQueueService();
  const [pending, setPending] = useState(false);
  if (session.status !== "authenticated") {
    return null;
  }
  const { utilisateur, role } = session.me;
  const initials = initialsOf(utilisateur.nom);
  const roleText = roleLabel(role, t);

  const leave = async () => {
    if (queue !== null && !(await queue.confirmLeave())) return;
    setPending(true);
    onFailure(null);
    try {
      await signOut(queryClient, api);
    } catch (error) {
      onFailure({ title: t("shell.profile.failed"), error: translateError(error, t) });
      setPending(false);
    }
  };

  return (
    <DropdownMenu.Root>
      <DropdownMenu.Trigger asChild>
        <button
          type="button"
          aria-label={t("shell.profile.label", { name: utilisateur.nom })}
          className="inline-flex size-9 cursor-pointer items-center justify-center rounded-full bg-selection-fond text-t-legende font-bold text-selection-texte"
        >
          {initials === "" ? <PersonIcon className="size-4" /> : <span aria-hidden="true">{initials}</span>}
        </button>
      </DropdownMenu.Trigger>
      <DropdownMenu.Portal>
        <DropdownMenu.Content align={ALIGN_END} sideOffset={6} className={MENU}>
          <DropdownMenu.Label className="flex flex-col gap-0.5 px-3 py-2">
            <span className="text-t-tableau font-semibold text-titre">{utilisateur.nom}</span>
            <span className="text-t-legende text-legende">{utilisateur.email}</span>
            {roleText !== "" && (
              <span className="text-t-legende text-texte-secondaire">{t("shell.profile.role", { role: roleText })}</span>
            )}
          </DropdownMenu.Label>
          <DropdownMenu.Separator className="my-1 h-px bg-filet" />
          <DropdownMenu.Item
            disabled={pending}
            onSelect={() => void leave()}
            className="flex min-h-9 cursor-pointer items-center gap-2 rounded-champ px-3 text-t-tableau text-texte outline-none data-[highlighted]:bg-entete-tableau data-[disabled]:opacity-50"
          >
            <SignOutIcon className="size-4 text-icone" />
            {pending ? t("shell.profile.signingOut") : t("shell.profile.signOut")}
          </DropdownMenu.Item>
          <InstallMenuItem />
        </DropdownMenu.Content>
      </DropdownMenu.Portal>
    </DropdownMenu.Root>
  );
}
