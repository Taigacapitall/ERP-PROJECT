import { readFileSync } from "node:fs";
import { join } from "node:path";

import { describe, expect, it } from "vitest";

import { WEB } from "../../files";

const read = (name: string): unknown => JSON.parse(readFileSync(join(WEB, name), "utf8"));
const record = (value: unknown): Record<string, unknown> => (typeof value === "object" && value !== null ? (value as Record<string, unknown>) : {});

describe("dépendances décidées pour E7b", () => {
  const pkg = record(read("package.json"));
  const dependencies = record(pkg.dependencies);

  it("@tanstack/react-virtual est épinglé en version exacte (3.14.32, publiée le 03/12/2026)", () => {
    expect(dependencies["@tanstack/react-virtual"]).toBe("3.14.32");
  });

  it("@tanstack/react-table n'est pas ajouté : le noyau d'E7a reste la seule source de vérité", () => {
    expect(Object.keys(dependencies).filter((name) => name.includes("react-table"))).toEqual([]);
  });

  it("le verrou contient la version décidée et sa seule dépendance, sans plage", () => {
    const packages = record(record(read("package-lock.json")).packages);
    expect(record(packages["node_modules/@tanstack/react-virtual"]).version).toBe("3.14.32");
    expect(record(packages["node_modules/@tanstack/virtual-core"]).version).toBe("3.19.17");
  });

  it("toutes les dépendances restent en version exacte", () => {
    const all = { ...dependencies, ...record(pkg.devDependencies) };
    expect(Object.entries(all).filter(([, version]) => !/^\d+\.\d+\.\d+$/.test(String(version)))).toEqual([]);
  });
});
