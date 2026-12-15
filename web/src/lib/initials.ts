/**
 * Initiales d'un nom pour l'avatar : première lettre du premier et du dernier mot (une seule lettre pour un mot
 * seul). Seules les LETTRES comptent (tout alphabet) : chiffres, symboles et emojis sont ignorés. Rend `""` s'il
 * n'y a aucune lettre : l'appelant affiche alors une icône neutre, jamais d'initiales inventées.
 */
export function initialsOf(name: string): string {
  const words = name
    .split(/[\s\-‐‑.]+/u)
    .map((word) => firstLetter(word))
    .filter((letter) => letter !== "");
  if (words.length === 0) {
    return "";
  }
  const first = words[0] ?? "";
  const last = words.length > 1 ? (words[words.length - 1] ?? "") : "";
  return `${first}${last}`.toLocaleUpperCase();
}

function firstLetter(word: string): string {
  const match = /\p{L}/u.exec(word);
  return match === null ? "" : match[0];
}
