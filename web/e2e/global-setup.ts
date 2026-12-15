import { execFileSync } from "node:child_process";
import { resolve } from "node:path";

export const CREDENTIALS_FILE = resolve(import.meta.dirname, ".credentials.json");

export function resetE2eDatabase(): void {
  const python = process.env.VORPAL_PYTHON ?? "python";
  const root = resolve(import.meta.dirname, "..", "..");
  execFileSync(python, ["scripts/dev_seed.py", "--credentials-file", CREDENTIALS_FILE], {
    cwd: root,
    stdio: ["ignore", "ignore", "inherit"],
  });
}

/** Remet les comptes de développement dans leur état d'origine AVANT chaque exécution (script D'E2, idempotent). */
export default function globalSetup(): void {
  if (process.env.VORPAL_E2E_SKIP_SEED === "1") {
    return;
  }
  resetE2eDatabase();
}
