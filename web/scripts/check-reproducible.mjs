// Construit deux fois et compare les empreintes de tous les fichiers produits.
import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import { readdirSync, readFileSync, rmSync } from "node:fs";
import { join, relative } from "node:path";
import { fileURLToPath } from "node:url";

const root = fileURLToPath(new URL("..", import.meta.url));
const vite = join(root, "node_modules", "vite", "bin", "vite.js");
const base = join(root, ".repro");

function fingerprint(directory) {
  const files = readdirSync(directory, { recursive: true, withFileTypes: true })
    .filter((entry) => entry.isFile())
    .map((entry) => join(entry.parentPath, entry.name))
    .sort();
  return files
    .map((file) => {
      const hash = createHash("sha256").update(readFileSync(file)).digest("hex");
      return `${hash}  ${relative(directory, file)}`;
    })
    .join("\n");
}

rmSync(base, { recursive: true, force: true });
const results = ["a", "b"].map((name) => {
  const outDir = join(base, name);
  execFileSync(process.execPath, [vite, "build", "--outDir", outDir, "--logLevel", "error"], {
    cwd: root,
    stdio: "inherit",
  });
  return fingerprint(outDir);
});
rmSync(base, { recursive: true, force: true });

if (results[0] !== results[1] || results[0] === "") {
  console.error("Build NON reproductible :\n--- 1\n" + results[0] + "\n--- 2\n" + results[1]);
  process.exit(1);
}
console.log(`Build reproductible : ${results[0].split("\n").length} fichiers identiques.`);
