import * as Dialog from "@radix-ui/react-dialog";
import { useRef } from "react";
import { useTranslation } from "react-i18next";

import { Button } from "@/components/ui/button";

export interface ConfirmDialogProps {
  readonly open: boolean;
  readonly title: string;
  readonly description: string;
  readonly confirmLabel: string;
  readonly onConfirm: () => void;
  readonly onCancel: () => void;
  readonly busy?: boolean;
}

export function ConfirmDialog(props: ConfirmDialogProps) {
  const { open, title, description, confirmLabel, onConfirm, onCancel, busy = false } = props;
  const { t } = useTranslation();
  // Sans `Dialog.Trigger`, Radix ne sait pas à qui rendre le focus : on le mémorise.
  const opener = useRef<HTMLElement | null>(null);
  return (
    <Dialog.Root
      open={open}
      onOpenChange={(next) => {
        if (!next && !busy) onCancel();
      }}
    >
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-40 bg-titre/40" />
        <Dialog.Content
          className="fixed top-1/2 left-1/2 z-50 flex w-full max-w-md -translate-x-1/2 -translate-y-1/2 flex-col gap-4 rounded-carte border border-bordure-champ bg-surface p-6"
          onOpenAutoFocus={() => {
            opener.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
          }}
          onCloseAutoFocus={(event) => {
            event.preventDefault();
            opener.current?.focus();
          }}
        >
          <Dialog.Title className="font-titre text-t-h2 text-titre">{title}</Dialog.Title>
          <Dialog.Description className="text-t-corps text-texte">{description}</Dialog.Description>
          <div className="flex justify-end gap-2">
            <Button variant="contour" onClick={onCancel} disabled={busy}>
              {t("ventes.confirm.cancel")}
            </Button>
            <Button onClick={onConfirm} disabled={busy} aria-busy={busy}>
              {confirmLabel}
            </Button>
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
