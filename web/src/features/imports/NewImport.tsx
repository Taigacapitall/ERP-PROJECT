import { useMutation, useQuery } from "@tanstack/react-query";
import { useState, type SubmitEvent } from "react";
import { useTranslation } from "react-i18next";

import { useApi } from "@/app/api-context";
import { downloadBlob } from "@/components/data-table/export/download";
import { Button } from "@/components/ui/button";
import { Card, CardTitle } from "@/components/ui/card";
import { SelectField } from "@/features/ventes/components/fields";
import { Table } from "@/features/accounting/shared";
import { pickLabel } from "@/lib/labels";

import { createBatch, downloadTemplate, inspectFile, proposeMapping, type Choices, type Mode, type Template, type TemplateId } from "./api";
import { importKey, useImportAccess } from "./hooks";
import { useFieldLabel } from "./labels";
import { Failure, Loading } from "./shared";

const ACCEPTED = ".xlsx,.xlsm,.csv";
const NONE = "";
const MODES = ["add_only", "update"] as const;

interface Selected {
  readonly file: File;
  readonly headers: string[];
  readonly choices: Choices;
}

export function NewImport({ templates, onCreated }: { readonly templates: readonly Template[]; readonly onCreated: (batchId: string) => void }) {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const { blocked } = useImportAccess();
  const [templateId, setTemplateId] = useState<TemplateId | null>(null);
  const [mode, setMode] = useState<Mode>("add_only");
  const [selected, setSelected] = useState<Selected | null>(null);
  const [inputKey, setInputKey] = useState(0);
  const template = templates.find((item) => item.id === templateId) ?? templates[0];

  const inspect = useMutation({
    mutationFn: (file: File) => inspectFile(api, file),
    onSuccess: (result, file) => {
      setSelected({ file, headers: result.sheets[0]?.headers ?? [], choices: {} });
    },
  });
  const download = useMutation({
    mutationFn: async (chosen: Template) => {
      const language = i18n.resolvedLanguage === "en" ? "en" : "fr";
      downloadBlob(await downloadTemplate(api, chosen.id, language), `${chosen.id}_${language}.xlsx`);
    },
  });

  if (template === undefined) return null;
  const restart = () => {
    setSelected(null);
    setInputKey((current) => current + 1);
    inspect.reset();
  };

  return (
    <Card className="flex flex-col gap-4">
      <CardTitle>{t("imports.new.title")}</CardTitle>
      <div className="flex flex-wrap items-end gap-4">
        <SelectField
          label={t("imports.new.template")}
          value={template.id}
          onChange={(event) => {
            setTemplateId(templates.find((item) => item.id === event.target.value)?.id ?? null);
            restart();
          }}
        >
          {templates.map((item) => (
            <option key={item.id} value={item.id}>
              {pickLabel(item.label, i18n.resolvedLanguage)}
            </option>
          ))}
        </SelectField>
        <SelectField
          label={t("imports.new.mode")}
          value={mode}
          onChange={(event) => {
            setMode(event.target.value as Mode);
          }}
        >
          {MODES.map((item) => (
            <option key={item} value={item}>
              {t(`imports.modes.${item}`)}
            </option>
          ))}
        </SelectField>
        <Button
          variant="contour"
          disabled={blocked || download.isPending}
          onClick={() => {
            download.mutate(template);
          }}
        >
          {t("imports.new.download")}
        </Button>
      </div>
      <Failure error={download.error} />
      <label className="flex flex-col gap-1 text-t-legende font-semibold text-titre">
        {t("imports.new.file")}
        <input
          key={inputKey}
          type="file"
          accept={ACCEPTED}
          disabled={blocked}
          className="min-h-9 text-t-corps text-texte"
          onChange={(event) => {
            const file = event.target.files?.[0];
            setSelected(null);
            inspect.reset();
            if (file !== undefined) inspect.mutate(file);
          }}
        />
      </label>
      {inspect.isPending && <Loading />}
      <Failure error={inspect.error} />
      {selected !== null && (
        <Columns
          key={template.id}
          template={template}
          mode={mode}
          selected={selected}
          onChoices={(choices) => {
            setSelected({ ...selected, choices });
          }}
          onCreated={onCreated}
        />
      )}
    </Card>
  );
}

function Columns({
  template,
  mode,
  selected,
  onChoices,
  onCreated,
}: {
  readonly template: Template;
  readonly mode: Mode;
  readonly selected: Selected;
  readonly onChoices: (choices: Choices) => void;
  readonly onCreated: (batchId: string) => void;
}) {
  const { t } = useTranslation();
  const api = useApi();
  const { entrepriseId, blocked } = useImportAccess();
  const label = useFieldLabel(template);
  const templateId = template.id;
  const mapping = useQuery({
    queryKey: importKey(entrepriseId, "mapping", templateId, selected.headers, selected.choices),
    queryFn: () => proposeMapping(api, templateId, selected.headers, selected.choices),
    placeholderData: (previous) => previous,
  });
  const create = useMutation({
    mutationFn: () => {
      const choices = Object.fromEntries((mapping.data?.fields ?? []).map((field) => [field.field, field.column]));
      return createBatch(api, selected.file, templateId, mode, choices);
    },
    onSuccess: (batch) => {
      onCreated(batch.id);
    },
  });

  if (mapping.data === undefined) {
    return mapping.isError ? <Failure error={mapping.error} onRetry={() => void mapping.refetch()} /> : <Loading />;
  }
  const fields = mapping.data.fields;
  const header = (index: number) => {
    const text = selected.headers[index] ?? "";
    return text.trim() === "" ? t("imports.columns.unnamed", { number: index + 1 }) : text;
  };
  const choose = (key: string, column: number | null) => {
    // Une colonne ne sert qu'à un champ : elle est retirée à celui qui l'avait.
    const next: Choices = Object.fromEntries(
      fields.map((field) => [field.field, column !== null && field.column === column ? null : field.column]),
    );
    next[key] = column;
    onChoices(next);
  };
  const submit = (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    create.mutate();
  };

  return (
    <form onSubmit={submit} className="flex flex-col gap-3">
      <h3 className="font-titre text-t-corps text-titre">{t("imports.columns.title")}</h3>
      <Table label={t("imports.columns.title")} headers={[t("imports.columns.field"), t("imports.columns.column")]}>
        {fields.map((field) => (
          <tr key={field.field}>
            <td className="border-t border-bordure-champ px-3 py-2">
              {label(field.field)}
              {field.required && <span className="text-t-legende text-titre">{` ${t("imports.columns.required")}`}</span>}
            </td>
            <td className="border-t border-bordure-champ px-3 py-2">
              <select
                aria-label={t("imports.columns.for", { field: label(field.field) })}
                value={field.column ?? NONE}
                onChange={(event) => {
                  choose(field.field, event.target.value === NONE ? null : Number(event.target.value));
                }}
                className="min-h-9 w-full rounded-champ border border-bordure-champ bg-surface px-3 text-t-corps text-texte"
              >
                <option value={NONE}>{t("imports.columns.none")}</option>
                {selected.headers.map((_, index) => (
                  <option key={index} value={index}>
                    {header(index)}
                  </option>
                ))}
              </select>
            </td>
          </tr>
        ))}
      </Table>
      {mapping.data.ambiguous.length > 0 && (
        <p className="text-t-corps text-titre">
          {t("imports.columns.ambiguous", { fields: mapping.data.ambiguous.map((item) => label(item.field)).join(", ") })}
        </p>
      )}
      {mapping.data.unmatched.length > 0 && (
        <p className="text-t-legende text-titre">
          {t("imports.columns.ignored", { columns: mapping.data.unmatched.map((item) => header(item.index)).join(", ") })}
        </p>
      )}
      {!mapping.data.complete && (
        <p role="status" className="text-t-corps font-semibold text-titre">
          {t("imports.columns.missing", { fields: mapping.data.missing_required.map((key) => label(key)).join(", ") })}
        </p>
      )}
      <Failure error={mapping.error ?? create.error} />
      <div>
        <Button type="submit" disabled={blocked || !mapping.data.complete || mapping.isFetching || create.isPending}>
          {t(create.isPending ? "imports.columns.preparing" : "imports.columns.prepare")}
        </Button>
      </div>
    </form>
  );
}
