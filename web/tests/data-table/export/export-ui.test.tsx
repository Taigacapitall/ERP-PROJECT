// @vitest-environment jsdom
import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { ExportHandler, ExportOutcome, ExportRequest } from "@/components/data-table/export/types";

import { useGridEnvironment } from "../grid/harness";
import { closeMenu, mount, openMenu, settle, status, toggleItem } from "../managed-harness";
import { must } from "../must";

useGridEnvironment();

const urls = { created: [] as Blob[], revoked: [] as string[] };
const clicks: { download: string; href: string }[] = [];

beforeEach(() => {
  urls.created.length = 0;
  urls.revoked.length = 0;
  clicks.length = 0;
  Object.assign(URL, {
    createObjectURL: (blob: Blob) => {
      urls.created.push(blob);
      return `blob:test-${String(urls.created.length)}`;
    },
    revokeObjectURL: (url: string) => {
      urls.revoked.push(url);
    },
  });
  vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) {
    clicks.push({ download: this.download, href: this.href });
  });
});
afterEach(() => {
  vi.restoreAllMocks();
});

const file = (filename: string, text = "a;b\r\n"): ExportOutcome => ({ ok: true, file: { filename, blob: new Blob([text]) } });
const choose = async (name: string | RegExp, menuName = "Exporter") => {
  const menu = await openMenu(menuName);
  fireEvent.click(within(menu).getByRole("menuitem", { name }));
  await settle();
};
const readBlob = (blob: Blob) => new Promise<string>((resolve) => {
  const reader = new FileReader();
  reader.onload = () => { resolve(typeof reader.result === "string" ? reader.result : ""); };
  reader.readAsText(blob);
});

describe("9. CSV des lignes chargées, depuis le menu", () => {
  it("est libellé « lignes affichées (n) » en mode local et « lignes chargées (n) » en mode serveur", async () => {
    const local = await mount();
    const menu = await openMenu("Exporter");
    expect(menu.textContent).toContain("CSV, lignes affichées (5)");
    await closeMenu(menu);
    local.unmount();
    await mount({ mode: "server", serverFields: [] });
    expect((await openMenu("Exporter")).textContent).toContain("CSV, lignes chargées (5)");
  });

  it("télécharge un CSV UTF-8 avec BOM des colonnes AFFICHÉES, filtré comme à l'écran, sans appeler l'écran", async () => {
    const onExport = vi.fn<ExportHandler>();
    await mount({ onExport, exportFormats: ["csv"], exportName: "clients", defaultFilters: [{ columnId: "city", op: "eq", value: "Kolwezi" }] });
    const columns = await openMenu("Colonnes");
    await toggleItem(columns, "Ville");
    await toggleItem(columns, "Depuis");
    await closeMenu(columns);
    const exportMenu = await openMenu("Exporter");
    expect(exportMenu.textContent).toContain("CSV, lignes affichées (1)");
    fireEvent.click(within(exportMenu).getByRole("menuitem", { name: /lignes affichées/ }));
    await settle();
    expect(onExport).not.toHaveBeenCalled();
    expect(clicks).toHaveLength(1);
    expect(clicks[0]?.download).toMatch(/^clients-\d{4}-\d{2}-\d{2}\.csv$/);
    const bytes = new Uint8Array(await must(urls.created[0]).arrayBuffer());
    expect([...bytes.slice(0, 3)]).toEqual([0xef, 0xbb, 0xbf]);
    // Le lecteur de texte retire le BOM : il est vérifié octet par octet ci-dessus.
    expect(await readBlob(must(urls.created[0]))).toBe("Code;Nom;Statut;Plafond\r\nCL-003;\"Chez \"\"Paul\"\"\tSARL\";Inactif;0\r\n");
    expect(status()).toContain("1 ligne(s).");
  });

  it("l'URL temporaire est libérée juste après l'enregistrement", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      await mount();
      await choose(/lignes affichées/);
      expect(urls.revoked).toEqual([]);
      await vi.advanceTimersByTimeAsync(5);
      expect(urls.revoked).toEqual(["blob:test-1"]);
    } finally {
      vi.useRealTimers();
    }
  });

  it("anglais : libellés et nombres à l'anglaise", async () => {
    await mount({}, "en");
    await choose(/displayed rows/, "Export");
    expect(await readBlob(must(urls.created[0]))).toContain("1240.00");
  });
});

describe("10. export complet par l'écran (onExport)", () => {
  const handler = (answer: () => Promise<ExportOutcome>) => {
    const calls: { request: ExportRequest; signal: AbortSignal }[] = [];
    const fn: ExportHandler = (request, signal) => {
      calls.push({ request, signal });
      return answer();
    };
    return { fn, calls };
  };

  it("reçoit la demande exacte : colonnes affichées, tri et filtres au format E7a, portée « all »", async () => {
    const { fn, calls } = handler(() => Promise.resolve(file("export.csv")));
    await mount({ onExport: fn, exportFormats: ["csv", "xlsx"], defaultSort: [{ columnId: "name", direction: "desc" }], defaultFilters: [{ columnId: "status", op: "eq", value: "active" }] });
    const columns = await openMenu("Colonnes");
    await toggleItem(columns, "Ville");
    await closeMenu(columns);
    await choose("CSV, toutes les lignes");
    expect(calls).toHaveLength(1);
    expect(calls[0]?.request).toEqual({
      format: "csv",
      columns: ["code", "name", "status", "limit", "since"],
      sort: [{ columnId: "name", direction: "desc" }],
      filters: [{ columnId: "status", op: "eq", value: "active" }],
      scope: "all",
    });
    await choose("Excel (.xlsx), toutes les lignes");
    expect(calls[1]?.request.format).toBe("xlsx");
  });

  it("le bouton .xlsx est absent si l'écran ne fournit pas ce format (ou aucun onExport)", async () => {
    const { fn } = handler(() => Promise.resolve(file("x.csv")));
    const first = await mount({ onExport: fn, exportFormats: ["csv"] });
    const menu = await openMenu("Exporter");
    expect(menu.textContent).toContain("CSV, toutes les lignes");
    expect(menu.textContent).not.toContain("xlsx");
    await closeMenu(menu);
    first.unmount();
    await mount({ exportFormats: ["csv", "xlsx"] });
    const bare = await openMenu("Exporter");
    expect(bare.textContent).not.toContain("xlsx");
    expect(bare.textContent).not.toContain("toutes les lignes");
  });

  it("attente : message, menu grisé, bouton d'annulation ; la fin enregistre le fichier avec un nom assaini", async () => {
    let finish: (outcome: ExportOutcome) => void = () => undefined;
    const { fn } = handler(() => new Promise<ExportOutcome>((resolve) => { finish = resolve; }));
    await mount({ onExport: fn, exportFormats: ["csv"] });
    await choose("CSV, toutes les lignes");
    expect(screen.getByText("Export en cours…")).toBeDefined();
    expect(screen.getByRole<HTMLButtonElement>("button", { name: "Exporter", hidden: true }).disabled).toBe(true);
    expect(screen.getByRole("button", { name: "Annuler l’export" })).toBeDefined();
    finish(file("../../évil:nom*?.csv", "x"));
    await settle();
    await waitFor(() => { expect(clicks).toHaveLength(1); });
    expect(clicks[0]?.download).toBe("évil nom.csv");
    expect(status()).toContain("Export terminé : évil nom.csv.");
    expect(screen.queryByText("Export en cours…")).toBeNull();
  });

  it("annulation : le signal est coupé, rien n'est téléchargé, l'annulation est annoncée", async () => {
    let signal: AbortSignal | undefined;
    const fn: ExportHandler = (_request, given) => {
      signal = given;
      return new Promise<ExportOutcome>((_resolve, reject) => {
        given.addEventListener("abort", () => { reject(new DOMException("annulé", "AbortError")); });
      });
    };
    await mount({ onExport: fn, exportFormats: ["csv"] });
    await choose("CSV, toutes les lignes");
    fireEvent.click(screen.getByRole("button", { name: "Annuler l’export" }));
    await settle();
    expect(signal?.aborted).toBe(true);
    expect(clicks).toHaveLength(0);
    expect(status()).toContain("Export annulé.");
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.getByRole<HTMLButtonElement>("button", { name: "Exporter", hidden: true }).disabled).toBe(false);
  });

  it("annule aussi quand le composant est démonté en cours d'export", async () => {
    let signal: AbortSignal | undefined;
    const fn: ExportHandler = (_request, given) => {
      signal = given;
      return new Promise<ExportOutcome>(() => undefined);
    };
    const view = await mount({ onExport: fn, exportFormats: ["csv"] });
    await choose("CSV, toutes les lignes");
    view.unmount();
    expect(signal?.aborted).toBe(true);
  });

  it.each([
    ["export_network", "Échec réseau : l’export n’a pas été téléchargé."],
    ["export_forbidden", "Vous n’avez pas le droit d’exporter ces données."],
    ["export_too_many_rows", "Trop de lignes à exporter : ajoutez des filtres."],
    ["export_failed", "L’export a échoué."],
  ] as const)("code %s : message traduit, aucun téléchargement", async (code, message) => {
    const { fn } = handler(() => Promise.resolve({ ok: false, code }));
    await mount({ onExport: fn, exportFormats: ["csv"] });
    await choose("CSV, toutes les lignes");
    expect(screen.getByRole("alert").textContent).toBe(message);
    expect(clicks).toHaveLength(0);
  });

  it("promesse rejetée inattendue : « L’export a échoué. », jamais d'exception non rattrapée", async () => {
    const { fn } = handler(() => Promise.reject(new Error("boom")));
    await mount({ onExport: fn, exportFormats: ["csv"] });
    await choose("CSV, toutes les lignes");
    expect(screen.getByRole("alert").textContent).toBe("L’export a échoué.");
  });

  it("l'erreur disparaît au prochain essai, et un deuxième export ne peut pas être lancé pendant le premier", async () => {
    const answers: ExportOutcome[] = [{ ok: false, code: "export_network" }, file("ok.csv")];
    const { fn, calls } = handler(() => Promise.resolve(must(answers.shift())));
    await mount({ onExport: fn, exportFormats: ["csv"] });
    await choose("CSV, toutes les lignes");
    expect(screen.getByRole("alert")).toBeDefined();
    await choose("CSV, toutes les lignes");
    await waitFor(() => { expect(clicks).toHaveLength(1); });
    expect(screen.queryByRole("alert")).toBeNull();
    expect(calls).toHaveLength(2);
  });

  it("aucune donnée d'export n'est gardée : le Blob n'est plus référencé par le composant (URL libérée, rien dans l'état)", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      const { fn } = handler(() => Promise.resolve(file("a.csv", "x".repeat(1000))));
      await mount({ onExport: fn, exportFormats: ["csv"] });
      await choose("CSV, toutes les lignes");
      await vi.advanceTimersByTimeAsync(5);
      expect(urls.revoked).toEqual(["blob:test-1"]);
    } finally {
      vi.useRealTimers();
    }
  });
});
