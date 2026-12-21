import { describe, expect, it } from "vitest";

import { cleanName, createView, deleteView, findView, overwriteView, renameView, setDefaultView } from "@/components/data-table/views/model";
import { EMPTY_VIEWS, MAX_VIEWS_PER_TABLE, MAX_VIEW_NAME_LENGTH, type ViewState } from "@/components/data-table/views/types";

const STATE: ViewState = { layout: { b: { hidden: true } }, sort: [{ columnId: "a", direction: "asc" }], filters: [{ columnId: "a", op: "eq", value: "x" }] };
const NEXT: ViewState = { layout: {}, sort: [], filters: [] };

function created(name: string, id = `id-${name}`, document = EMPTY_VIEWS) {
  const result = createView(document, name, STATE, id);
  if (!result.ok) throw new Error(result.code);
  return result.value;
}

describe("5. vues : créer, renommer, écraser, supprimer, défaut", () => {
  it("crée une vue avec son état et son nom nettoyé", () => {
    const { document, view } = created("  Mes   impayés ");
    expect(view.name).toBe("Mes impayés");
    expect(document.views).toEqual([view]);
    expect(view.layout).toEqual(STATE.layout);
  });

  it("refuse un nom vide, trop long, avec caractères de contrôle ou déjà pris (casse et accents ignorés)", () => {
    const { document } = created("Impayés");
    const code = (name: string) => {
      const result = createView(document, name, STATE, "n");
      return result.ok ? "ok" : result.code;
    };
    expect(code("   ")).toBe("view_empty_name");
    expect(code("x".repeat(MAX_VIEW_NAME_LENGTH + 1))).toBe("view_name_too_long");
    expect(code("x".repeat(MAX_VIEW_NAME_LENGTH))).toBe("ok");
    expect(code("a\u0000b")).toBe("view_invalid_name");
    expect(code("a\nb")).toBe("view_invalid_name");
    expect(code("impayes")).toBe("view_duplicate_name");
    expect(code("IMPAYÉS")).toBe("view_duplicate_name");
  });

  it("plafonne à 20 vues par table (paramètre)", () => {
    expect(MAX_VIEWS_PER_TABLE).toBe(20);
    let document = EMPTY_VIEWS;
    for (let n = 0; n < MAX_VIEWS_PER_TABLE; n += 1) document = created(`v${String(n)}`, `id${String(n)}`, document).document;
    const result = createView(document, "de trop", STATE, "extra");
    expect(result).toEqual({ ok: false, code: "view_too_many" });
    expect(createView(EMPTY_VIEWS, "a", STATE, "1", 1).ok).toBe(true);
    expect(createView(created("a").document, "b", STATE, "2", 1)).toEqual({ ok: false, code: "view_too_many" });
  });

  it("renomme (même nom accepté pour elle-même, doublon refusé)", () => {
    const first = created("Alpha");
    const both = created("Beta", "id-beta", first.document).document;
    const renamed = renameView(both, "id-Alpha", "Alpha 2");
    expect(renamed.ok && findView(renamed.value, "id-Alpha")?.name).toBe("Alpha 2");
    expect(renameView(both, "id-Alpha", "ALPHA").ok).toBe(true);
    expect(renameView(both, "id-Alpha", "beta")).toEqual({ ok: false, code: "view_duplicate_name" });
    expect(renameView(both, "id-Alpha", "")).toEqual({ ok: false, code: "view_empty_name" });
    expect(renameView(both, "absente", "x")).toEqual({ ok: false, code: "view_unknown" });
  });

  it("écrase l'état en gardant l'identifiant et le nom", () => {
    const { document } = created("Alpha");
    const result = overwriteView(document, "id-Alpha", NEXT);
    expect(result.ok && findView(result.value, "id-Alpha")).toEqual({ ...NEXT, id: "id-Alpha", name: "Alpha" });
    expect(overwriteView(document, "absente", NEXT)).toEqual({ ok: false, code: "view_unknown" });
  });

  it("supprime ; supprimer la vue par défaut retire le défaut", () => {
    const { document } = created("Alpha");
    const withDefault = setDefaultView(document, "id-Alpha");
    expect(withDefault.ok && withDefault.value.defaultId).toBe("id-Alpha");
    const removed = withDefault.ok ? deleteView(withDefault.value, "id-Alpha") : withDefault;
    expect(removed.ok && removed.value).toEqual({ views: [], defaultId: null });
    expect(deleteView(document, "absente")).toEqual({ ok: false, code: "view_unknown" });
  });

  it("définit puis retire la vue par défaut ; refuse une vue inconnue", () => {
    const { document } = created("Alpha");
    expect(setDefaultView(document, "absente")).toEqual({ ok: false, code: "view_unknown" });
    const set = setDefaultView(document, "id-Alpha");
    const cleared = set.ok ? setDefaultView(set.value, null) : set;
    expect(cleared.ok && cleared.value.defaultId).toBeNull();
  });

  it("n'altère jamais le document d'entrée", () => {
    const { document } = created("Alpha");
    const frozen = JSON.stringify(document);
    renameView(document, "id-Alpha", "B");
    overwriteView(document, "id-Alpha", NEXT);
    deleteView(document, "id-Alpha");
    expect(JSON.stringify(document)).toBe(frozen);
  });

  it("cleanName normalise Unicode et réduit les espaces", () => {
    const cleaned = cleanName("Cafe\u0301   du  sud");
    expect(cleaned).toEqual({ ok: true, value: "Café du sud" });
  });
});
