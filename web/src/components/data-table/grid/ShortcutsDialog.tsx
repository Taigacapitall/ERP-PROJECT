import * as Dialog from "@radix-ui/react-dialog";
import { useTranslation } from "react-i18next";

import { cn } from "@/lib/utils";

import { BUTTON, OVERLAY, PANEL, TITLE } from "./dialog-styles";

const SHORTCUTS = [
  "arrows",
  "homeEnd",
  "ctrlHomeEnd",
  "pages",
  "sort",
  "sortAdd",
  "filter",
  "select",
  "selectRange",
  "selectAll",
  "edit",
  "extend",
  "copy",
  "paste",
  "clear",
  "resize",
  "help",
] as const;

/** Liste des raccourcis du tableau (touche « ? » ou bouton d'aide). */
export function ShortcutsDialog({ onClose }: { readonly onClose: () => void }) {
  const { t } = useTranslation();
  return (
    <Dialog.Root open onOpenChange={(open) => { if (!open) onClose(); }}>
      <Dialog.Portal>
        <Dialog.Overlay className={OVERLAY} />
        <Dialog.Content className={PANEL}>
          <Dialog.Title className={TITLE}>{t("dataTable.help.heading")}</Dialog.Title>
          <Dialog.Description className="text-t-legende text-texte-secondaire">{t("dataTable.help.description")}</Dialog.Description>
          <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-2 text-t-tableau">
            {SHORTCUTS.map((id) => (
              <div key={id} className="contents">
                <dt className="font-semibold text-titre">{t(`dataTable.help.keys.${id}`)}</dt>
                <dd>{t(`dataTable.help.actions.${id}`)}</dd>
              </div>
            ))}
          </dl>
          <Dialog.Close className={cn(BUTTON, "self-end")}>{t("dataTable.help.close")}</Dialog.Close>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
