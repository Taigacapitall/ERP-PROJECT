import * as Dialog from "@radix-ui/react-dialog";
import { useRef, type ReactNode } from "react";

import { cn } from "@/lib/utils";

export interface FormDialogProps {
  readonly title: string;
  readonly description: string;
  readonly onClose: () => void;
  /** Envoi en cours : la boîte ne se ferme pas. */
  readonly busy?: boolean;
  /** Panneau latéral à droite au lieu d'une boîte centrée. */
  readonly side?: boolean;
  /** Boîte large (saisie en lignes). */
  readonly wide?: boolean;
  readonly children: ReactNode;
}

/** Boîte de dialogue montée = ouverte. Le focus revient à l'élément qui l'a ouverte (C-13). */
export function FormDialog({ title, description, onClose, busy = false, side = false, wide = false, children }: FormDialogProps) {
  const opener = useRef<HTMLElement | null>(null);
  return (
    <Dialog.Root
      open
      onOpenChange={(next) => {
        if (!next && !busy) onClose();
      }}
    >
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-40 bg-titre/40" />
        <Dialog.Content
          className={cn(
            "fixed z-50 flex flex-col gap-4 overflow-y-auto border border-bordure-champ bg-surface p-6",
            side
              ? "inset-y-0 right-0 w-full max-w-2xl"
              : cn(
                  "top-1/2 left-1/2 max-h-screen w-full -translate-x-1/2 -translate-y-1/2 rounded-carte",
                  wide ? "max-w-5xl" : "max-w-xl",
                ),
          )}
          onOpenAutoFocus={() => {
            opener.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
          }}
          onCloseAutoFocus={(event) => {
            event.preventDefault();
            opener.current?.focus();
          }}
          onEscapeKeyDown={(event) => {
            // Échap ferme d'abord la liste d'une combobox ouverte, pas la boîte.
            if (event.target instanceof HTMLElement && event.target.getAttribute("aria-expanded") === "true") {
              event.preventDefault();
            }
          }}
        >
          <Dialog.Title className="font-titre text-t-h2 text-titre">{title}</Dialog.Title>
          <Dialog.Description className="text-t-corps text-texte-secondaire">{description}</Dialog.Description>
          {children}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
