import { createHash } from "node:crypto";
import { readdirSync, readFileSync } from "node:fs";
import { join, relative, sep } from "node:path";
import { fileURLToPath } from "node:url";

import type { Plugin } from "vite";

const TEMPLATE = fileURLToPath(new URL("./sw.js", import.meta.url));
const PUBLIC = fileURLToPath(new URL("../public", import.meta.url));

/** Génère `sw.js` : liste triée de tous les fichiers du build et empreinte de leur contenu (reproductible). */
export function vorpalPwa(): Plugin {
  return {
    name: "vorpal-pwa",
    apply: "build",
    enforce: "post",
    generateBundle(_options, bundle) {
      const files = new Map<string, string | Uint8Array>();
      for (const [name, output] of Object.entries(bundle)) {
        files.set(`/${name}`, output.type === "chunk" ? output.code : output.source);
      }
      for (const entry of readdirSync(PUBLIC, { recursive: true, withFileTypes: true })) {
        if (!entry.isFile()) continue;
        const path = join(entry.parentPath, entry.name);
        files.set(`/${relative(PUBLIC, path).split(sep).join("/")}`, readFileSync(path));
      }
      if (!files.has("/index.html")) {
        this.error("pwa_missing_index_html");
      }
      const names = [...files.keys()].sort();
      const template = readFileSync(TEMPLATE, "utf8");
      const hash = createHash("sha256").update(template);
      for (const name of names) {
        hash.update(name).update(files.get(name) ?? "");
      }
      const source = template
        .replace("__VERSION__", hash.digest("hex").slice(0, 16))
        .replace("__FILES__", JSON.stringify(names));
      this.emitFile({ type: "asset", fileName: "sw.js", source });
    },
  };
}
