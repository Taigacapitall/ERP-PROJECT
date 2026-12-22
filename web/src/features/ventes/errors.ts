import { ApiProblem } from "@/api/problem";
import { frVentesErrors } from "@/i18n/locales/ventes.fr";

type VentesErrorCode = keyof typeof frVentesErrors;

function isVentesErrorCode(code: string): code is VentesErrorCode {
  return Object.hasOwn(frVentesErrors, code);
}

export interface VentesError {
  readonly key: `errors.codes.${VentesErrorCode}`;
  readonly params?: Readonly<Record<string, string | number>>;
}

/** Codes propres à Ventes → clé i18n ; `null` sinon (l'appelant retombe sur `translateError`). */
export function ventesErrorKey(error: unknown): VentesError | null {
  if (!(error instanceof ApiProblem) || !isVentesErrorCode(error.code)) {
    return null;
  }
  return { key: `errors.codes.${error.code}` };
}
