import { describe, expect, it } from "vitest";

import { createDesktopCache, createDesktopFetch, createDesktopQueue, type Invoke } from "../src/desktop/bridge";

function memory() {
  const documents = new Map<string, { value: string | null; rev: number }>();
  let intruder: string | null = null;
  const invoke: Invoke = (command, args = {}) => {
    const name = args.name as string;
    const current = documents.get(name) ?? { value: null, rev: 0 };
    if (command === "store_read") return Promise.resolve(current);
    if (intruder !== null) {
      documents.set(name, { value: intruder, rev: current.rev + 1 });
      intruder = null;
      return Promise.resolve(false);
    }
    if (args.rev !== null && args.rev !== current.rev) return Promise.resolve(false);
    documents.set(name, { value: args.value as string | null, rev: current.rev + 1 });
    return Promise.resolve(true);
  };
  return { invoke, documents, interfere: (value: string) => (intruder = value) };
}

const add = (item: number) => (current: unknown) => [...((current as number[] | null) ?? []), item];

describe("stockage bureau", () => {
  it("ne perd aucune écriture simultanée", async () => {
    const queue = createDesktopQueue(memory().invoke);
    await Promise.all([1, 2, 3].map((item) => queue.update(add(item))));
    expect(await queue.read()).toEqual([1, 2, 3]);
  });

  it("recalcule après l'écriture d'un autre processus", async () => {
    const backend = memory();
    const queue = createDesktopQueue(backend.invoke);
    backend.interfere("[9]");
    await queue.update(add(1));
    expect(await queue.read()).toEqual([9, 1]);
  });

  it("n'écrit rien sur undefined et efface sur destroy", async () => {
    const backend = memory();
    const cache = createDesktopCache(backend.invoke);
    await createDesktopQueue(backend.invoke).update(() => undefined);
    expect(backend.documents.size).toBe(0);
    await cache.destroy();
    expect(await cache.read()).toBeNull();
  });
});

describe("accès à l'API", () => {
  it("transmet chemin, méthode et corps", async () => {
    let sent: unknown;
    const send = createDesktopFetch((_command, args) => {
      sent = args?.request;
      return Promise.resolve({ status: 204, headers: [], body: [] });
    });
    const response = await send(new Request("http://tauri.localhost/api/v1/x?a=1", { method: "POST", body: "é" }));
    expect(response.status).toBe(204);
    expect(sent).toMatchObject({ method: "POST", path: "/api/v1/x?a=1", body: [195, 169] });
  });

  it("une panne réseau rejette, une annulation reste une annulation", async () => {
    const down = createDesktopFetch(() => Promise.reject(new Error("network")));
    await expect(down(new Request("http://tauri.localhost/api/v1/x"))).rejects.toBeInstanceOf(TypeError);
    const stuck = createDesktopFetch(() => new Promise(() => undefined));
    const controller = new AbortController();
    const pending = stuck(new Request("http://tauri.localhost/api/v1/x", { signal: controller.signal }));
    controller.abort();
    await expect(pending).rejects.toMatchObject({ name: "AbortError" });
  });
});
