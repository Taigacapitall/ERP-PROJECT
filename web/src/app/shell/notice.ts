import type { TranslatedError } from "@/i18n/apiErrors";

/** Échec d'une action de la coquille (changement d'entreprise, déconnexion) à annoncer sous la barre supérieure. */
export interface ShellNotice {
  readonly title: string;
  readonly error: TranslatedError;
}

export type NoticeSetter = (notice: ShellNotice | null) => void;
