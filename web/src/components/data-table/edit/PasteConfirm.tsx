import * as Dialog from "@radix-ui/react-dialog";
import { useTranslation } from "react-i18next";

import { BUTTON, OVERLAY, PANEL, PRIMARY, TITLE } from "../grid/dialog-styles";

interface Props {
  readonly kind: "paste" | "clear";
  readonly cells: number;
  readonly rows: number;
  readonly onConfirm: () => void;
  readonly onCancel: () => void;
}

/** Confirmation d'un gros collage ou effacement (seuil = prop `confirmPasteAbove`). */
export function PasteConfirm({ kind, cells, rows, onConfirm, onCancel }: Props) {
  const { t } = useTranslation();
  return (
    <Dialog.Root open onOpenChange={(open) => { if (!open) onCancel(); }}>
      <Dialog.Portal>
        <Dialog.Overlay className={OVERLAY} />
        <Dialog.Content className={PANEL}>
          <Dialog.Title className={TITLE}>{t(`dataTable.edit.confirm.${kind}Heading`)}</Dialog.Title>
          <Dialog.Description className="text-t-corps text-texte">
            {t(`dataTable.edit.confirm.${kind}Description`, { cells, rows })}
          </Dialog.Description>
          <div className="flex flex-wrap justify-end gap-2">
            <Dialog.Close className={BUTTON}>{t("dataTable.edit.confirm.cancel")}</Dialog.Close>
            <button type="button" onClick={onConfirm} className={PRIMARY}>{t("dataTable.edit.confirm.apply")}</button>
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
