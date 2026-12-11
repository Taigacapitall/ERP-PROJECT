// Génère src/design/tailwind-theme.css depuis docs/design/tokens.json (ADR-015).
// `--check` échoue si le fichier est périmé. tokens.css reste généré par le script Python d'E0.
import { readFileSync, writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const TOKENS = new URL("../../docs/design/tokens.json", import.meta.url);
const OUTPUT = new URL("../src/design/tailwind-theme.css", import.meta.url);

export function render(tokens) {
  const out = [
    "/* GÉNÉRÉ par web/scripts/generate-theme.mjs depuis docs/design/tokens.json.",
    "   Ne pas modifier à la main : changer tokens.json puis relancer `npm run theme`. */",
    "",
    "@theme {",
    "  /* Les échelles par défaut de Tailwind sont supprimées : seuls les jetons existent. */",
    "  --color-*: initial;",
    "  --font-*: initial;",
    "  --text-*: initial;",
    "  --radius-*: initial;",
    "  --shadow-*: initial;",
    "",
    "  --color-transparent: transparent;",
    "  --color-current: currentColor;",
  ];
  for (const [name, color] of Object.entries(tokens.palette)) {
    out.push(`  --color-${name}: ${color.hex.toUpperCase()};`);
  }
  for (const key of ["titre", "corps"]) {
    const font = tokens.polices[key];
    const family = [font.famille, ...font.repli]
      .map((name) => (name === "sans-serif" ? name : `"${name}"`))
      .join(", ");
    out.push(`  --font-${key}: ${family};`);
  }
  // Préfixe « t- » : sans lui, la taille « legende » et la couleur « legende » seraient confondues.
  for (const [name, style] of Object.entries(tokens.typographie)) {
    out.push(`  --text-t-${name}: ${style["taille-px"]}px;`);
    out.push(`  --text-t-${name}--line-height: ${style["interligne-px"]}px;`);
    out.push(`  --text-t-${name}--font-weight: ${style.poids};`);
    if ("interlettrage-em" in style) {
      out.push(`  --text-t-${name}--letter-spacing: ${style["interlettrage-em"]}em;`);
    }
  }
  for (const [name, px] of Object.entries(tokens.rayons)) {
    out.push(`  --radius-${name}: ${px}px;`);
  }
  out.push(`  --spacing: ${tokens.espacement.base}px;`);
  for (const [name, value] of Object.entries(tokens.ombres)) {
    out.push(`  --shadow-${name}: ${value};`);
  }
  out.push(`  --default-transition-duration: ${tokens.mouvement["duree-ms"]}ms;`);
  out.push(`  --default-transition-timing-function: ${tokens.mouvement.courbe};`);
  out.push("}", "");

  // Rôles sémantiques : suivent le thème actif (data-theme), via les variables --t-* de tokens.css.
  const roles = new Set(Object.values(tokens.semantique).flatMap((theme) => Object.keys(theme)));
  out.push("@theme inline {");
  for (const role of roles) {
    out.push(`  --color-${role}: var(--t-${role});`);
  }
  out.push("}");
  return `${out.join("\n")}\n`;
}

const css = render(JSON.parse(readFileSync(TOKENS, "utf8")));
if (process.argv.includes("--check")) {
  let current = "";
  try {
    current = readFileSync(OUTPUT, "utf8");
  } catch {
    // fichier absent : périmé
  }
  if (current !== css) {
    console.error("tailwind-theme.css est périmé : lancer `npm run theme`.");
    process.exit(1);
  }
  console.log("tailwind-theme.css est à jour.");
} else {
  writeFileSync(OUTPUT, css, "utf8");
  console.log(`écrit : ${fileURLToPath(OUTPUT)}`);
}
