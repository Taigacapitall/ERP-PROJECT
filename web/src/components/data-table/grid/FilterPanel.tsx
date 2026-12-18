import * as Dialog from "@radix-ui/react-dialog";
import { useId, useState } from "react";
import { useTranslation } from "react-i18next";

import type { ErrorCode, FilterOp, FilterSpec, TableLanguage } from "../core";

import { BUTTON, FIELD, OVERLAY, PANEL, PRIMARY, TITLE } from "./dialog-styles";
import { formFromSpec, needsValue, specFromForm, type FilterForm } from "./filter-spec";
import type { GridColumn } from "./types";

interface Props<Row> {
  readonly column: GridColumn<Row>;
  readonly ops: readonly FilterOp[];
  /** Filtre déjà posé sur cette colonne, s'il y en a un. */
  readonly initial: FilterSpec | undefined;
  readonly language: TableLanguage;
  /** Code d'erreur du noyau si ce filtre serait refusé (valeur, opérateur, requête serveur). */
  readonly validate: (spec: FilterSpec) => ErrorCode | null;
  readonly onApply: (spec: FilterSpec) => void;
  readonly onClear: () => void;
  readonly onClose: () => void;
}

/** Panneau de filtre d'une colonne : une condition, validée par le noyau avant d'être posée. */
export function FilterPanel<Row>({ column, ops, initial, language, validate, onApply, onClear, onClose }: Props<Row>) {
  const { t } = useTranslation();
  const ids = { op: useId(), first: useId(), second: useId() };
  const [form, setForm] = useState<FilterForm>(() => formFromSpec(column, initial, ops, language));
  const [error, setError] = useState<ErrorCode | null>(null);
  const change = (patch: Partial<FilterForm>) => {
    setForm({ ...form, ...patch });
    setError(null);
  };
  const submit = () => {
    const built = specFromForm(column, form, language);
    const code = built.ok ? validate(built.value) : built.code;
    if (built.ok && code === null) onApply(built.value);
    else setError(code);
  };
  const options = column.options ?? [];
  const input = (id: string, value: string, set: (text: string) => void, label: string) => {
    if (column.type === "enum") {
      return (
        <div className="flex flex-col gap-1">
          <label htmlFor={id}>{label}</label>
          <select id={id} value={value} onChange={(event) => { set(event.target.value); }} className={FIELD}>
            {options.map((option) => (
              <option key={option.value} value={option.value}>{option.label}</option>
            ))}
          </select>
        </div>
      );
    }
    return (
      <div className="flex flex-col gap-1">
        <label htmlFor={id}>{label}</label>
        <input
          id={id}
          type={column.type === "date" ? "date" : "text"}
          inputMode={column.type === "amount" ? "decimal" : undefined}
          value={value}
          onChange={(event) => { set(event.target.value); }}
          className={FIELD}
        />
      </div>
    );
  };
  return (
    <Dialog.Root open onOpenChange={(open) => { if (!open) onClose(); }}>
      <Dialog.Portal>
        <Dialog.Overlay className={OVERLAY} />
        <Dialog.Content className={PANEL}>
          <Dialog.Title className={TITLE}>{t("dataTable.filter.heading", { column: column.header })}</Dialog.Title>
          <Dialog.Description className="text-t-legende text-texte-secondaire">{t("dataTable.filter.description")}</Dialog.Description>
          <form
            onSubmit={(event) => {
              event.preventDefault();
              submit();
            }}
            className="flex flex-col gap-3"
          >
            <div className="flex flex-col gap-1">
              <label htmlFor={ids.op}>{t("dataTable.filter.operator")}</label>
              <select id={ids.op} value={form.op} onChange={(event) => { change({ op: event.target.value as FilterOp }); }} className={FIELD}>
                {ops.map((op) => (
                  <option key={op} value={op}>{t(`dataTable.ops.${op}`)}</option>
                ))}
              </select>
            </div>
            {needsValue(form.op) && form.op === "in" && (
              <fieldset className="flex flex-col gap-1">
                <legend>{t("dataTable.filter.values")}</legend>
                {options.map((option) => (
                  <label key={option.value} className="flex items-center gap-2">
                    <input
                      type="checkbox"
                      checked={form.list.includes(option.value)}
                      onChange={() => {
                        change({ list: form.list.includes(option.value) ? form.list.filter((item) => item !== option.value) : [...form.list, option.value] });
                      }}
                    />
                    {option.label}
                  </label>
                ))}
              </fieldset>
            )}
            {needsValue(form.op) && form.op === "between" && (
              <>
                {input(ids.first, form.first, (text) => { change({ first: text }); }, t("dataTable.filter.from"))}
                {input(ids.second, form.second, (text) => { change({ second: text }); }, t("dataTable.filter.to"))}
              </>
            )}
            {needsValue(form.op) && form.op !== "in" && form.op !== "between" &&
              input(ids.first, form.first, (text) => { change({ first: text }); }, t("dataTable.filter.value"))}
            {error !== null && (
              <p role="alert" className="text-t-legende text-titre">{t(`dataTable.errors.${error}`)}</p>
            )}
            <div className="flex flex-wrap justify-end gap-2">
              {initial !== undefined && (
                <button type="button" onClick={onClear} className={BUTTON}>{t("dataTable.filter.clear")}</button>
              )}
              <Dialog.Close className={BUTTON}>{t("dataTable.filter.cancel")}</Dialog.Close>
              <button type="submit" className={PRIMARY}>{t("dataTable.filter.apply")}</button>
            </div>
          </form>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
