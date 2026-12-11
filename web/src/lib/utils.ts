import { clsx, type ClassValue } from "clsx";
import { extendTailwindMerge } from "tailwind-merge";

// Sans cette déclaration, tailwind-merge prendrait « text-t-corps » (taille) pour une couleur et
// le supprimerait au profit de « text-texte ».
const twMerge = extendTailwindMerge({
  extend: {
    theme: {
      text: ["t-h1", "t-h2", "t-sous-titre", "t-corps", "t-tableau", "t-chiffres", "t-legende"],
      radius: ["carte", "champ", "pilule"],
      shadow: ["carte"],
    },
  },
});

export function cn(...inputs: ClassValue[]): string {
  return twMerge(clsx(inputs));
}
