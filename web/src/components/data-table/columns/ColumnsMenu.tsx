import * as DropdownMenu from "@radix-ui/react-dropdown-menu";
import { useTranslation } from "react-i18next";

import { CheckIcon } from "../grid/icons";
import { ALIGN, ENTRY, LABEL, MENU, NOTE, PILL } from "../menu-styles";

import { canFreeze, canHide, frozenCount, isDefaultLayout, isFrozen, isHidden, MAX_FROZEN_COLUMNS } from "./state";
import type { ColumnLayout, ManagedColumn } from "./types";

interface Props<Row> {
  readonly columns: readonly ManagedColumn<Row>[];
  readonly layout: ColumnLayout;
  readonly onToggleHidden: (id: string) => void;
  readonly onToggleFrozen: (id: string) => void;
  readonly onReset: () => void;
}

// Les menus restent ouverts après un choix : on règle plusieurs colonnes d'affilée.
const stay = (event: Event) => {
  event.preventDefault();
};

/** Afficher, masquer et figer les colonnes. Le texte des refus est écrit dans le menu, pas seulement grisé. */
export function ColumnsMenu<Row>({ columns, layout, onToggleHidden, onToggleFrozen, onReset }: Props<Row>) {
  const { t } = useTranslation();
  const visible = columns.filter((column) => !isHidden(layout, column.id));
  const onlyOne = visible.length === 1;
  const freezeFull = frozenCount(columns, layout) >= MAX_FROZEN_COLUMNS && visible.length > MAX_FROZEN_COLUMNS;
  return (
    <DropdownMenu.Root>
      <DropdownMenu.Trigger className={PILL}>{t("dataTable.columns.menu")}</DropdownMenu.Trigger>
      <DropdownMenu.Portal>
        <DropdownMenu.Content align={ALIGN} sideOffset={4} className={MENU}>
          <DropdownMenu.Group>
            <DropdownMenu.Label className={LABEL}>{t("dataTable.columns.show")}</DropdownMenu.Label>
            {columns.map((column) => (
              <DropdownMenu.CheckboxItem
                key={column.id}
                checked={!isHidden(layout, column.id)}
                disabled={!isHidden(layout, column.id) && !canHide(columns, layout, column.id)}
                onSelect={stay}
                onCheckedChange={() => {
                  onToggleHidden(column.id);
                }}
                className={ENTRY}
              >
                <span className="inline-flex size-4 items-center justify-center">
                  <DropdownMenu.ItemIndicator>
                    <CheckIcon />
                  </DropdownMenu.ItemIndicator>
                </span>
                {column.header}
              </DropdownMenu.CheckboxItem>
            ))}
            {onlyOne && <p className={NOTE}>{t("dataTable.columns.lastVisible")}</p>}
          </DropdownMenu.Group>
          <DropdownMenu.Separator className="my-1 h-px bg-filet" />
          <DropdownMenu.Group>
            <DropdownMenu.Label className={LABEL}>{t("dataTable.columns.freeze")}</DropdownMenu.Label>
            {visible.map((column) => (
              <DropdownMenu.CheckboxItem
                key={column.id}
                checked={isFrozen(layout, column.id)}
                disabled={!isFrozen(layout, column.id) && !canFreeze(columns, layout, column.id)}
                onSelect={stay}
                onCheckedChange={() => {
                  onToggleFrozen(column.id);
                }}
                className={ENTRY}
              >
                <span className="inline-flex size-4 items-center justify-center">
                  <DropdownMenu.ItemIndicator>
                    <CheckIcon />
                  </DropdownMenu.ItemIndicator>
                </span>
                {column.header}
              </DropdownMenu.CheckboxItem>
            ))}
            {freezeFull && <p className={NOTE}>{t("dataTable.columns.freezeLimit", { max: MAX_FROZEN_COLUMNS })}</p>}
          </DropdownMenu.Group>
          <DropdownMenu.Separator className="my-1 h-px bg-filet" />
          <DropdownMenu.Item disabled={isDefaultLayout(layout)} onSelect={onReset} className={ENTRY}>
            {t("dataTable.columns.reset")}
          </DropdownMenu.Item>
        </DropdownMenu.Content>
      </DropdownMenu.Portal>
    </DropdownMenu.Root>
  );
}
