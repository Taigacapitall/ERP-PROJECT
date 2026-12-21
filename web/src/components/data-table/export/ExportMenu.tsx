import * as DropdownMenu from "@radix-ui/react-dropdown-menu";
import { useTranslation } from "react-i18next";

import { ALIGN, ENTRY, MENU, PILL } from "../menu-styles";

import type { ExportFormat, ExportScope } from "./types";

interface Props {
  /** Nombre de lignes du CSV client. */
  readonly rows: number;
  /** Mode local : les lignes chargées sont les lignes affichées (libellé plus juste après un filtre). */
  readonly local: boolean;
  /** Formats que l'écran sait produire côté serveur. */
  readonly serverFormats: readonly ExportFormat[];
  readonly running: boolean;
  readonly onChoose: (format: ExportFormat, scope: ExportScope) => void;
  readonly onCancel: () => void;
}

export function ExportMenu({ rows, local, serverFormats, running, onChoose, onCancel }: Props) {
  const { t, i18n } = useTranslation();
  const count = new Intl.NumberFormat(i18n.language).format(rows);
  return (
    <>
      <DropdownMenu.Root>
        <DropdownMenu.Trigger disabled={running} className={PILL}>
          {t("dataTable.export.menu")}
        </DropdownMenu.Trigger>
        <DropdownMenu.Portal>
          <DropdownMenu.Content align={ALIGN} sideOffset={4} className={MENU}>
            <DropdownMenu.Item
              className={ENTRY}
              onSelect={() => {
                onChoose("csv", "loaded");
              }}
            >
              {t(local ? "dataTable.export.csvDisplayed" : "dataTable.export.csvLoaded", { rows: count })}
            </DropdownMenu.Item>
            {serverFormats.includes("csv") && (
              <DropdownMenu.Item
                className={ENTRY}
                onSelect={() => {
                  onChoose("csv", "all");
                }}
              >
                {t("dataTable.export.csvAll")}
              </DropdownMenu.Item>
            )}
            {serverFormats.includes("xlsx") && (
              <DropdownMenu.Item
                className={ENTRY}
                onSelect={() => {
                  onChoose("xlsx", "all");
                }}
              >
                {t("dataTable.export.xlsxAll")}
              </DropdownMenu.Item>
            )}
          </DropdownMenu.Content>
        </DropdownMenu.Portal>
      </DropdownMenu.Root>
      {running && (
        <button type="button" onClick={onCancel} className={PILL}>
          {t("dataTable.export.cancel")}
        </button>
      )}
    </>
  );
}
