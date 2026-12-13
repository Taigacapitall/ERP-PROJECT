import type { TFunction } from "i18next";

import { ApiProblem } from "@/api/problem";

import { fr } from "./locales/fr";

type ErrorCode = keyof typeof fr.errors.codes;

export function isKnownErrorCode(code: string): code is ErrorCode {
  return Object.hasOwn(fr.errors.codes, code);
}

export interface TranslatedError {
  readonly message: string;
  /** Référence de support, seulement quand le code est inconnu ou l'erreur interne. */
  readonly reference: string | null;
}

/** Message affichable : jamais `detail`, `title` ni `Error.message` (texte technique). */
export function translateError(
  error: unknown,
  t: TFunction,
  /** Texte propre à un écran pour un code précis (ex. mot de passe actuel faux). */
  overrides: Readonly<Partial<Record<string, () => string>>> = {},
): TranslatedError {
  if (!(error instanceof ApiProblem)) {
    return { message: t("errors.unknown"), reference: null };
  }
  const override = Object.hasOwn(overrides, error.code) ? overrides[error.code] : undefined;
  if (override !== undefined) {
    return { message: override(), reference: null };
  }
  const known = isKnownErrorCode(error.code);
  const needsReference = (!known || error.status >= 500) && error.requestId !== null;
  return {
    message: isKnownErrorCode(error.code) ? t(`errors.codes.${error.code}`) : t("errors.unknown"),
    reference: needsReference ? t("errors.reference", { requestId: error.requestId }) : null,
  };
}
