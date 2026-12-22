// @vitest-environment jsdom
import { act, cleanup, renderHook, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { createPayment, issueInvoice } from "@/features/ventes/api";
import { useCustomerNames } from "@/features/ventes/hooks/useCustomerNames";
import { useInvoiceSummaries } from "@/features/ventes/hooks/useInvoiceSummaries";
import { useListQuery, type ListPage } from "@/features/ventes/hooks/useListQuery";
import { useVentesAccess } from "@/features/ventes/hooks/useVentesAccess";

import { json, me, problem } from "../auth/fake-api";
import { harness } from "./harness";

afterEach(cleanup);

const LIST = "/api/v1/customers";
const change = (name: string) => ({ sort: [], filters: [], params: [["sort", name]] }) as never;
const uuid = (n: number) => `10000000-0000-4000-8000-${String(n).padStart(12, "0")}`;

type Item = { readonly id: string };
const toRow = (item: Item) => item.id;

function listConfig(seen: string[][]) {
  return {
    resource: "test",
    toRow,
    fetchPage: (_api: unknown, params: readonly (readonly [string, string])[]): Promise<ListPage<Item>> => {
      seen.push(params.map(([k, v]) => `${k}=${v}`));
      const cursor = params.find(([k]) => k === "cursor")?.[1];
      const sort = params.find(([k]) => k === "sort")?.[1] ?? "";
      const next = cursor === undefined;
      return Promise.resolve({ items: [{ id: `${sort}${next ? "-1" : "-2"}` }], next_cursor: next ? "c1" : null, has_more: next });
    },
  };
}

describe("useListQuery", () => {
  it("attend le premier onQueryChange, accumule, puis repart à la page 1", async () => {
    const seen: string[][] = [];
    const config = listConfig(seen);
    const { wrapper } = harness();
    const { result } = renderHook(() => useListQuery(config), { wrapper });
    expect(result.current.ready).toBe(false);
    expect(seen).toHaveLength(0);

    act(() => { result.current.onQueryChange(change("a")); });
    await waitFor(() => { expect(result.current.rows).toEqual(["a-1"]); });
    expect(seen).toHaveLength(1);

    act(() => {
      result.current.loadMore();
      result.current.loadMore();
    });
    await waitFor(() => { expect(result.current.rows).toEqual(["a-1", "a-2"]); });
    expect(seen).toHaveLength(2);
    expect(result.current.hasMore).toBe(false);

    act(() => { result.current.onQueryChange(change("b")); });
    await waitFor(() => { expect(result.current.rows).toEqual(["b-1"]); });
    expect(seen.at(-1)).toEqual(["sort=b"]);
  });

  it("annule la requête remplacée et ignore sa réponse", async () => {
    const signals: AbortSignal[] = [];
    let release: (page: ListPage<Item>) => void = () => undefined;
    const config = {
      resource: "slow",
      toRow,
      fetchPage: (_api: unknown, params: readonly (readonly [string, string])[], signal: AbortSignal) => {
        signals.push(signal);
        if (params[0]?.[1] === "old") {
          return new Promise<ListPage<Item>>((resolve) => {
            release = resolve;
          });
        }
        return Promise.resolve({ items: [{ id: "new" }], next_cursor: null, has_more: false });
      },
    };
    const { wrapper } = harness();
    const { result } = renderHook(() => useListQuery(config), { wrapper });
    act(() => { result.current.onQueryChange(change("old")); });
    await waitFor(() => { expect(signals).toHaveLength(1); });
    act(() => { result.current.onQueryChange(change("new")); });
    await waitFor(() => { expect(result.current.rows).toEqual(["new"]); });
    expect(signals[0]?.aborted).toBe(true);
    await act(() => {
      release({ items: [{ id: "stale" }], next_cursor: null, has_more: false });
      return Promise.resolve();
    });
    expect(result.current.rows).toEqual(["new"]);
  });

  it("ne montre rien de l'entreprise précédente après une bascule", async () => {
    const seen: string[][] = [];
    const config = listConfig(seen);
    const { wrapper, session } = harness();
    const { result, rerender } = renderHook(() => useListQuery(config), { wrapper });
    act(() => { result.current.onQueryChange(change("a")); });
    await waitFor(() => { expect(result.current.rows).toHaveLength(1); });
    session.me = me({ entreprise: { id: "c2", slug: "beta", nom: "Beta", statut: "active" } });
    rerender();
    expect(result.current.ready).toBe(false);
    expect(result.current.rows).toEqual([]);
    expect(seen).toHaveLength(1);
  });
});

describe("lots", () => {
  it("demande 30 clients en 3 requêtes, paramètre sous 500 caractères", async () => {
    const lengths: number[] = [];
    const { api, wrapper } = harness({}, (request) => {
      lengths.push((new URL(request.url).searchParams.get("filter[id][in]") ?? "").length);
    });
    api.on("GET", LIST, () => json({ items: [], next_cursor: null, has_more: false }));
    const ids = Array.from({ length: 30 }, (_, n) => uuid(n));
    renderHook(() => useCustomerNames(ids), { wrapper });
    await waitFor(() => { expect(api.callsTo("GET", LIST)).toHaveLength(3); });
    expect(Math.max(...lengths)).toBeLessThanOrEqual(500);
  });

  it("garde les noms par identifiant et ne redemande que les nouveaux", async () => {
    const { api, wrapper } = harness();
    api.on("GET", LIST, () =>
      json({ items: [{ partner: { id: uuid(1), name: "Alpha" } }], next_cursor: null, has_more: false }),
    );
    const { result, rerender } = renderHook(({ ids }) => useCustomerNames(ids), {
      wrapper,
      initialProps: { ids: [uuid(1)] },
    });
    await waitFor(() => { expect(result.current.get(uuid(1))).toBe("Alpha"); });
    rerender({ ids: [uuid(1), uuid(2)] });
    await waitFor(() => { expect(api.callsTo("GET", LIST)).toHaveLength(2); });
    expect(result.current.get(uuid(1))).toBe("Alpha");
    expect(result.current.has(uuid(2))).toBe(false);
  });

  it("demande 60 résumés en 2 lots", async () => {
    const { api, wrapper } = harness();
    api.on("GET", "/api/v1/invoice-summaries", () => json({ items: [] }));
    const ids = Array.from({ length: 60 }, (_, n) => uuid(n));
    renderHook(() => useInvoiceSummaries(ids), { wrapper });
    await waitFor(() => { expect(api.callsTo("GET", "/api/v1/invoice-summaries")).toHaveLength(2); });
  });
});

describe("accès et écritures", () => {
  it("lit permissions et lecture seule dans la session", () => {
    const { wrapper, session } = harness();
    const { result, rerender } = renderHook(() => useVentesAccess(), { wrapper });
    expect(result.current.can("ventes.create")).toBe(true);
    expect(result.current.can("ventes.admin")).toBe(false);
    expect(result.current.readOnly).toBe(false);
    session.me = me({ abonnement: { lecture_seule: true } as never });
    rerender();
    expect(result.current.readOnlyReasonKey).toBe("ventes.readOnly.reason");
  });

  it("rend un résultat explicite, envoie la clé et jamais d'If-Match à l'émission", async () => {
    const { api, client } = harness();
    api.on("POST", "/api/v1/payments", () => problem(403, "subscription_read_only"));
    api.on("POST", "/api/v1/invoices/x/issue", () => json({ id: "x" }, 200, { ETag: '"v2"' }));
    const refused = await createPayment(client, {
      idempotencyKey: "k1",
      payload: { customer_id: "c", amount: "1.00", currency: "USD", method: "CASH" },
    });
    expect(refused).toMatchObject({ ok: false, problem: { code: "subscription_read_only" } });
    expect(api.callsTo("POST", "/api/v1/payments")[0]?.headers.get("Idempotency-Key")).toBe("k1");
    const issued = await issueInvoice(client, { id: "x" });
    expect(issued).toMatchObject({ ok: true, etag: '"v2"' });
    expect(api.callsTo("POST", "/api/v1/invoices/x/issue")[0]?.headers.has("If-Match")).toBe(false);
  });
});
