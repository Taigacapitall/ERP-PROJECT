import * as Dialog from "@radix-ui/react-dialog";
import * as DropdownMenu from "@radix-ui/react-dropdown-menu";
import { useRef, useState, type SyntheticEvent } from "react";
import { useTranslation } from "react-i18next";

import { cn } from "@/lib/utils";

import { BUTTON, FIELD, OVERLAY, PANEL, PRIMARY, TITLE } from "../grid/dialog-styles";
import { ALIGN, ENTRY, LABEL, MENU, NOTE, PILL } from "../menu-styles";

import type { ViewErrorCode } from "./model";
import type { Retention, SavedView, ViewsDocument } from "./types";

export interface ViewActions {
  readonly apply: (id: string) => void;
  /** Un code d'erreur est renvoyé tel quel : le dialogue l'affiche (`dataTable.errors.<code>`). */
  readonly save: (name: string) => ViewErrorCode | null;
  readonly rename: (id: string, name: string) => ViewErrorCode | null;
  readonly overwrite: (id: string) => void;
  readonly remove: (id: string) => void;
  readonly setDefault: (id: string | null) => void;
}

interface Props {
  readonly list: ViewsDocument;
  readonly max: number;
  readonly retention: Retention;
  readonly actions: ViewActions;
}

type Open = "save" | "manage" | null;

function NameField({ id, label, value, onChange, error }: { readonly id: string; readonly label: string; readonly value: string; readonly onChange: (next: string) => void; readonly error: ViewErrorCode | null }) {
  const { t } = useTranslation();
  const messageId = `${id}-error`;
  return (
    <div className="flex flex-col gap-1">
      <label htmlFor={id} className="text-t-legende text-texte-secondaire">
        {label}
      </label>
      <input
        id={id}
        value={value}
        autoComplete="off"
        aria-invalid={error === null ? undefined : true}
        aria-describedby={error === null ? undefined : messageId}
        onChange={(event) => {
          onChange(event.target.value);
        }}
        className={FIELD}
      />
      {error !== null && (
        <p id={messageId} role="alert" className="text-t-legende text-titre">
          {t(`dataTable.errors.${error}`)}
        </p>
      )}
    </div>
  );
}

function SaveDialog({ retention, save, onClose }: { readonly retention: Retention; readonly save: ViewActions["save"]; readonly onClose: () => void }) {
  const { t } = useTranslation();
  const [name, setName] = useState("");
  const [error, setError] = useState<ViewErrorCode | null>(null);
  const submit = (event: SyntheticEvent) => {
    event.preventDefault();
    const failure = save(name);
    if (failure === null) onClose();
    else setError(failure);
  };
  return (
    <>
      <Dialog.Title className={TITLE}>{t("dataTable.views.saveHeading")}</Dialog.Title>
      <Dialog.Description className="text-t-legende text-texte-secondaire">
        {t("dataTable.views.saveDescription")} {t(retention === "session" ? "dataTable.views.retentionSession" : "dataTable.views.retentionPersistent")}
      </Dialog.Description>
      <form onSubmit={submit} className="flex flex-col gap-3">
        <NameField id="view-name" label={t("dataTable.views.nameLabel")} value={name} onChange={(next) => { setName(next); setError(null); }} error={error} />
        <div className="flex justify-end gap-2">
          <Dialog.Close type="button" className={BUTTON}>
            {t("dataTable.views.cancel")}
          </Dialog.Close>
          <button type="submit" className={PRIMARY}>
            {t("dataTable.views.submit")}
          </button>
        </div>
      </form>
    </>
  );
}

function ManageRow({ view, isDefault, actions }: { readonly view: SavedView; readonly isDefault: boolean; readonly actions: ViewActions }) {
  const { t } = useTranslation();
  const [renaming, setRenaming] = useState(false);
  const [name, setName] = useState(view.name);
  const [error, setError] = useState<ViewErrorCode | null>(null);
  const [confirming, setConfirming] = useState(false);
  return (
    <li className="flex flex-col gap-2 border-b border-filet pb-2">
      <p className="text-t-corps text-titre">
        {view.name}
        {isDefault && <span className="text-t-legende text-texte-secondaire"> ({t("dataTable.views.defaultMark")})</span>}
      </p>
      {renaming ? (
        <form
          onSubmit={(event) => {
            event.preventDefault();
            const failure = actions.rename(view.id, name);
            if (failure === null) setRenaming(false);
            else setError(failure);
          }}
          className="flex flex-col gap-2"
        >
          <NameField id={`rename-${view.id}`} label={t("dataTable.views.renameLabel", { name: view.name })} value={name} onChange={(next) => { setName(next); setError(null); }} error={error} />
          <button type="submit" className={cn(PRIMARY, "self-start")}>
            {t("dataTable.views.renameConfirm")}
          </button>
        </form>
      ) : (
        <div className="flex flex-wrap gap-2">
          <button type="button" className={BUTTON} onClick={() => { actions.apply(view.id); }}>{t("dataTable.views.apply")}</button>
          <button type="button" className={BUTTON} onClick={() => { setName(view.name); setRenaming(true); }}>{t("dataTable.views.rename")}</button>
          <button type="button" className={BUTTON} onClick={() => { actions.overwrite(view.id); }}>{t("dataTable.views.overwrite")}</button>
          <button type="button" className={BUTTON} onClick={() => { actions.setDefault(isDefault ? null : view.id); }}>
            {t(isDefault ? "dataTable.views.clearDefault" : "dataTable.views.makeDefault")}
          </button>
          {confirming ? (
            <button type="button" className={PRIMARY} onClick={() => { actions.remove(view.id); }}>{t("dataTable.views.confirmDelete")}</button>
          ) : (
            <button type="button" className={BUTTON} onClick={() => { setConfirming(true); }}>{t("dataTable.views.delete")}</button>
          )}
        </div>
      )}
    </li>
  );
}

/** Menu des vues enregistrées + dialogues d'enregistrement et de gestion. Le focus revient au bouton d'origine. */
export function ViewsMenu({ list, max, retention, actions }: Props) {
  const { t } = useTranslation();
  const [open, setOpen] = useState<Open>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  return (
    <>
      <DropdownMenu.Root>
        <DropdownMenu.Trigger ref={trigger} className={PILL}>
          {t("dataTable.views.menu")}
        </DropdownMenu.Trigger>
        <DropdownMenu.Portal>
          <DropdownMenu.Content align={ALIGN} sideOffset={4} className={MENU}>
            <DropdownMenu.Label className={LABEL}>{t("dataTable.views.applyHeading")}</DropdownMenu.Label>
            {list.views.length === 0 && <p className={NOTE}>{t("dataTable.views.none")}</p>}
            {list.views.map((view) => (
              <DropdownMenu.Item key={view.id} className={ENTRY} onSelect={() => { actions.apply(view.id); }}>
                {view.name}
                {view.id === list.defaultId && <span className="text-t-legende text-texte-secondaire">({t("dataTable.views.defaultMark")})</span>}
              </DropdownMenu.Item>
            ))}
            <DropdownMenu.Separator className="my-1 h-px bg-filet" />
            <DropdownMenu.Item className={ENTRY} disabled={list.views.length >= max} onSelect={() => { setOpen("save"); }}>
              {t("dataTable.views.save")}
            </DropdownMenu.Item>
            <DropdownMenu.Item className={ENTRY} disabled={list.views.length === 0} onSelect={() => { setOpen("manage"); }}>
              {t("dataTable.views.manage")}
            </DropdownMenu.Item>
          </DropdownMenu.Content>
        </DropdownMenu.Portal>
      </DropdownMenu.Root>
      <Dialog.Root open={open !== null} onOpenChange={(next) => { if (!next) setOpen(null); }}>
        <Dialog.Portal>
          <Dialog.Overlay className={OVERLAY} />
          <Dialog.Content
            className={PANEL}
            onCloseAutoFocus={(event) => {
              event.preventDefault();
              trigger.current?.focus();
            }}
          >
            {open === "save" && <SaveDialog retention={retention} save={actions.save} onClose={() => { setOpen(null); }} />}
            {open === "manage" && (
              <>
                <Dialog.Title className={TITLE}>{t("dataTable.views.manageHeading")}</Dialog.Title>
                <Dialog.Description className="text-t-legende text-texte-secondaire">{t("dataTable.views.manageDescription")}</Dialog.Description>
                <p className="text-t-legende text-texte-secondaire">{t("dataTable.views.usage", { used: list.views.length, max })}</p>
                <ul className="flex flex-col gap-2">
                  {list.views.map((view) => (
                    <ManageRow key={view.id} view={view} isDefault={view.id === list.defaultId} actions={actions} />
                  ))}
                </ul>
                <Dialog.Close className={cn(BUTTON, "self-end")}>{t("dataTable.views.close")}</Dialog.Close>
              </>
            )}
          </Dialog.Content>
        </Dialog.Portal>
      </Dialog.Root>
    </>
  );
}
