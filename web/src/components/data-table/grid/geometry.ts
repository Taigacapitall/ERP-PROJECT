// Géométrie dynamique posée par référence DOM. La virtualisation a besoin de positions par ligne (`top`) et
// de gabarits de colonnes calculés ; or `tests/design.test.ts` interdit l'attribut `style` dans `src/`. Ces
// valeurs sont des dimensions, jamais des couleurs ni des espacements hors jetons (arbitrage A-05 du rapport).
export type Box = Readonly<Record<string, string>>;

export const px = (value: number) => `${String(value)}px`;

export function setBox(node: HTMLElement | null, box: Box): void {
  if (node === null) return;
  for (const [property, value] of Object.entries(box)) node.style.setProperty(property, value);
}
