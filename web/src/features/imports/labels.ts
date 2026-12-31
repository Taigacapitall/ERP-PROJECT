import type { ParseKeys } from "i18next";
import { useTranslation } from "react-i18next";

import { pickLabel } from "@/lib/labels";

import type { Template } from "./api";

/** Libellé d'un champ de modèle (fourni par le serveur en deux langues). */
export function useFieldLabel(template: Template | undefined) {
  const { i18n } = useTranslation();
  return (key: string | null) => {
    if (key === null) return "";
    const found = template?.fields.find((field) => field.key === key);
    return found === undefined ? key : pickLabel(found.label, i18n.resolvedLanguage);
  };
}

/** Texte d'un code stable du serveur ; un code nouveau s'affiche tel quel plutôt que de disparaître. */
export function useCodeText() {
  const { t, i18n } = useTranslation();
  return (group: "problems" | "reasons" | "fileWarnings", code: string) => {
    const key = `imports.${group}.${code}` as ParseKeys;
    // Clé construite à l'exécution : son existence est vérifiée avant de la traduire.
    return i18n.exists(key) ? (t as (name: string) => string)(key) : code;
  };
}
