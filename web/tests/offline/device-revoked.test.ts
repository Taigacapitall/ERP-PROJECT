// Session 1, correction 1 : poste révoqué, les saisies restent sur le poste, marquées « à revoir ».
import { createWriteQueue, type NewOperation, type QueueStore } from "@vorpal/offline-core";
import { describe, expect, it, vi } from "vitest";

import { createApiClient } from "@/api/client";

const op = (id: string, companyId: string): NewOperation => ({
  kind: "customer.create",
  entityId: id,
  idempotencyKey: `k-${id}`,
  owner: { userId: "u1", companyId },
  body: { name: id },
  label: id,
  sent: false,
});

function memory(): QueueStore {
  let value: unknown;
  return {
    read: () => Promise.resolve(value),
    update: (change) => {
      value = change(value);
      return Promise.resolve();
    },
  };
}

describe("poste révoqué", () => {
  it("marque « à revoir » les saisies de l'entreprise, sans rien effacer", async () => {
    const queue = createWriteQueue(memory());
    await queue.add(op("a", "c1"));
    await queue.add(op("b", "c1"));
    await queue.add(op("x", "c2"));
    expect(await queue.block("c1", { status: 403, code: "device_revoked" })).toBe("ok");
    const view = await queue.view();
    expect(view.operations.map((item) => [item.entityId, item.status, item.problem?.code])).toEqual([
      ["a", "review", "device_revoked"],
      ["b", "review", "device_revoked"],
      ["x", "pending", undefined],
    ]);
    expect(view.history.filter((entry) => entry.code === "device_revoked")).toHaveLength(2);
  });

  it("sans entreprise connue, marque toutes les saisies en attente", async () => {
    const queue = createWriteQueue(memory());
    await queue.add(op("a", "c1"));
    await queue.add(op("x", "c2"));
    await queue.block(null, { status: 403, code: "device_revoked" });
    expect((await queue.view()).operations.map((item) => item.status)).toEqual(["review", "review"]);
  });

  it("le client prévient puis ferme la session sur 403 device_revoked", async () => {
    const calls: string[] = [];
    const api = createApiClient({
      baseUrl: "http://vorpal.test",
      onDeviceRevoked: () => calls.push("revoked"),
      onSessionExpired: vi.fn(() => calls.push("signed-out")),
      fetch: () =>
        Promise.resolve(
          new Response(JSON.stringify({ status: 403, code: "device_revoked" }), {
            status: 403,
            headers: { "Content-Type": "application/problem+json" },
          }),
        ),
    });
    api.csrf.set("jeton");
    await expect(api.http.GET("/healthz")).rejects.toMatchObject({ code: "device_revoked" });
    expect(calls).toEqual(["revoked", "signed-out"]);
    expect(api.csrf.get()).toBeNull();
  });
});
