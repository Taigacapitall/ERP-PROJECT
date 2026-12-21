// Nom de fichier sûr (E7d) : un nom venant de l'écran ou d'un serveur n'est jamais fait confiance. Pur.
export const MAX_FILE_NAME_LENGTH = 100;

const FORBIDDEN = /[\\/:*?"<>|\p{Cc}\p{Cf}\p{Zl}\p{Zp}]/gu;
// Noms réservés de Windows, avec ou sans extension.
const RESERVED = /^(?:con|prn|aux|nul|com[1-9]|lpt[1-9])$/iu;

/** Nom + extension, sans chemin, sans caractère interdit, sans nom réservé, de longueur bornée. */
export function safeFileName(name: string, extension: string, fallback: string): string {
  const base = name
    .normalize()
    .replace(FORBIDDEN, " ")
    .replace(/\s+/gu, " ")
    .replace(/^[\s.]+|[\s.]+$/gu, "");
  const dotted = base.toLowerCase().endsWith(`.${extension}`) ? base.slice(0, -(extension.length + 1)) : base;
  const trimmed = Array.from(dotted).slice(0, MAX_FILE_NAME_LENGTH).join("").replace(/[\s.]+$/gu, "");
  const stem = trimmed === "" || RESERVED.test(trimmed) ? fallback : trimmed;
  return `${stem}.${extension}`;
}

/** Date locale du jour, `aaaa-mm-jj`, pour suffixer un nom de fichier. */
export function isoToday(now: Date = new Date()): string {
  const month = String(now.getMonth() + 1).padStart(2, "0");
  const day = String(now.getDate()).padStart(2, "0");
  return `${String(now.getFullYear())}-${month}-${day}`;
}
