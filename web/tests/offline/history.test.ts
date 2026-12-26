import { expect, it } from "vitest";

import { createWriteQueue, type QueueStore } from "@vorpal/offline-core";

it("journalise un conflit, un nouvel essai, un envoi et un abandon, dans l'ordre", async () => {
  let saved: unknown = null;
  const store: QueueStore = {
    read: () => Promise.resolve(saved),
    update: (change) => {
      saved = change(saved);
      return Promise.resolve();
    },
  };
  const queue = createWriteQueue(store, { now: () => 1 });
  const owner = { userId: "u", companyId: "c" };
  const add = (entityId: string) =>
    queue.add({ kind: "customer.create", entityId, idempotencyKey: entityId, owner, body: {}, label: entityId, sent: false });
  await add("a");
  await queue.flush(owner, () => Promise.resolve({ type: "refused", problem: { status: 409, code: "conflict" } }));
  await queue.retry("a");
  await queue.flush(owner, () => Promise.resolve({ type: "done" }));
  await add("b");
  await queue.discard("b");
  const { history } = await queue.view();
  expect(history.map((entry) => `${entry.entityId}:${entry.event}`)).toEqual(["a:queued", "a:sending", "a:refused", "a:retried", "a:sending", "a:sent", "b:queued", "b:discarded"]);
  expect(history.at(-1)?.body).toEqual({});
});

it("garde les saisies abandonnées et purge les réussites après 30 jours", async () => {
  let saved: unknown = null;
  let time = 0;
  const queue = createWriteQueue(
    { read: () => Promise.resolve(saved), update: (change) => { saved = change(saved); return Promise.resolve(); } },
    { now: () => time },
  );
  const owner = { userId: "u", companyId: "c" };
  const add = (entityId: string) =>
    queue.add({ kind: "customer.create", entityId, idempotencyKey: entityId, owner, body: { name: entityId }, label: entityId, sent: false });
  await add("a");
  await queue.flush(owner, () => Promise.resolve({ type: "done" }));
  await add("b");
  await queue.discard("b");
  time = 31 * 24 * 60 * 60 * 1000;
  await add("c");
  expect((await queue.view()).history.map((entry) => entry.entityId)).toEqual(["b", "b", "c"]);
});
