export interface Labels {
  readonly fr: string;
  readonly en: string;
}

/** Libellé de donnée du catalogue dans la langue de l'interface (repli : français). */
export function pickLabel(labels: Labels, language: string | undefined): string {
  return language?.toLowerCase().startsWith("en") === true ? labels.en : labels.fr;
}
