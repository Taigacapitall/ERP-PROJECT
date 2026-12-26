import { createWriteQueue, OPERATION_KINDS, retryDelay, type NewOperation, type Operation, type QueueStore, type SendResult } from "@vorpal/offline-core";
import { describe, expect, it } from "vitest";

const OWNER = { userId: "u1", companyId: "c1" };

function memory(initial?: unknown) {
  let value = initial;
  let full = false;
  const store: QueueStore = {
    read: () => Promise.resolve(value),
    update: (change) => {
      if (full) return Promise.reject(new Error("quota"));
      value = change(value);
      return Promise.resolve();
    },
  };
  return { store, raw: () => value, fill: () => (full = true) };
}

const op = (id: string, over: Partial<NewOperation> = {}): NewOperation => ({
  kind: "customer.create",
  entityId: id,
  idempotencyKey: `k-${id}`,
  owner: OWNER,
  body: { name: id },
  label: id,
  sent: false,
  ...over,
});

const payment = (id: string, customer: string) => op(id, { kind: "payment.create", body: { customer_id: customer, amount: "10.00" } });
const down: SendResult = { type: "retry", problem: { status: 0, code: "network_error" } };

function recorder(answer: (operation: Operation) => SendResult = () => ({ type: "done" })) {
  const seen: string[] = [];
  return {
    seen,
    send: (operation: Operation) => {
      seen.push(operation.entityId);
      return Promise.resolve(answer(operation));
    },
  };
}

describe("file d'écriture (J2)", () => {
  it("n'autorise que trois types, sans numéro ni état de document", async () => {
    const queue = createWriteQueue(memory().store);
    expect(OPERATION_KINDS).toEqual(["customer.create", "payment.create", "invoice.draft"]);
    expect(await queue.add(op("a", { kind: "invoice.issue" as never }))).toBe("forbidden");
    expect(await queue.add(op("b", { kind: "invoice.draft", body: { number: "F-1" } }))).toBe("forbidden");
    expect((await queue.view()).operations).toHaveLength(0);
  });

  it("rejoue dans l'ordre, sans doublon d'enregistrement", async () => {
    const queue = createWriteQueue(memory().store);
    for (const id of ["a", "b", "c", "a"]) await queue.add(op(id));
    const api = recorder();
    expect((await queue.flush(OWNER, api.send)).sent).toBe(3);
    expect(api.seen).toEqual(["a", "b", "c"]);
    expect((await queue.view()).operations).toHaveLength(0);
  });

  it("coupure : attente croissante, ordre gardé, marque « envoyée » écrite avant l'envoi", async () => {
    let clock = 1000;
    const disk = memory();
    const queue = createWriteQueue(disk.store, { now: () => clock });
    await queue.add(op("a"));
    await queue.add(op("b"));
    const report = await queue.flush(OWNER, () => {
      expect(JSON.stringify(disk.raw())).toContain('"sent":true');
      return Promise.resolve(down);
    });
    expect(report).toMatchObject({ sent: 0, stopped: "wait", nextAt: clock + retryDelay(1) });
    const early = recorder();
    await queue.flush(OWNER, early.send);
    expect(early.seen).toEqual([]);
    clock += retryDelay(1);
    const late = recorder();
    await queue.flush(OWNER, late.send);
    expect(late.seen).toEqual(["a", "b"]);
  });

  it("respecte le délai d'un 429, même au retour du réseau", async () => {
    const queue = createWriteQueue(memory().store, { now: () => 0 });
    await queue.add(op("a"));
    const report = await queue.flush(OWNER, () => Promise.resolve({ type: "retry", problem: { status: 429, code: "too_many_requests" }, retryAfterMs: 90_000 }));
    expect(report.nextAt).toBe(90_000);
    await queue.hurry();
    expect((await queue.view()).operations[0]?.nextAttemptAt).toBe(90_000);
  });

  it("refus métier : « à revoir », conservée ; les dépendantes attendent, les autres partent", async () => {
    const queue = createWriteQueue(memory().store);
    await queue.add(op("client"));
    await queue.add(payment("paiement", "client"));
    await queue.add(op("autre"));
    const api = recorder((item) =>
      item.entityId === "client" ? { type: "refused", problem: { status: 422, code: "validation_error" } } : { type: "done" },
    );
    await queue.flush(OWNER, api.send);
    expect(api.seen).toEqual(["client", "autre"]);
    expect((await queue.view()).operations.map((item) => [item.entityId, item.status])).toEqual([
      ["client", "review"],
      ["paiement", "pending"],
    ]);
    await queue.discard("client");
    expect((await queue.view()).operations).toMatchObject([{ entityId: "paiement", status: "review", problem: { code: "dependency_removed" } }]);
  });

  it.each(["auth", "blocked"] as const)("pause %s : rien n'est compté ni marqué", async (reason) => {
    const queue = createWriteQueue(memory().store);
    await queue.add(op("a"));
    expect((await queue.flush(OWNER, () => Promise.resolve({ type: "pause", reason }))).stopped).toBe(reason);
    expect((await queue.view()).operations[0]).toMatchObject({ status: "pending", attempts: 0 });
  });

  it("n'envoie jamais au nom d'un autre utilisateur ni d'une autre entreprise", async () => {
    const queue = createWriteQueue(memory().store);
    await queue.add(op("a"));
    const api = recorder();
    await queue.flush({ userId: "u2", companyId: "c1" }, api.send);
    await queue.flush({ userId: "u1", companyId: "c2" }, api.send);
    expect(api.seen).toEqual([]);
    expect((await queue.view()).operations).toHaveLength(1);
  });

  it("un seul envoi à la fois entre deux onglets (bail), repris après un onglet fermé", async () => {
    let clock = 0;
    const disk = memory();
    const first = createWriteQueue(disk.store, { now: () => clock, holder: "1" });
    const second = createWriteQueue(disk.store, { now: () => clock, holder: "2" });
    await first.add(op("a"));
    void first.flush(OWNER, () => new Promise<SendResult>(() => undefined)); // onglet fermé pendant l'envoi
    await new Promise((resolve) => setTimeout(resolve, 10));
    const api = recorder();
    expect((await second.flush(OWNER, api.send)).stopped).toBe("busy");
    clock = 60_000;
    await second.flush(OWNER, api.send);
    expect(api.seen).toEqual(["a"]);
    expect((await second.view()).operations).toHaveLength(0);
  });

  it("stockage plein : dit que rien n'est enregistré", async () => {
    const disk = memory();
    const queue = createWriteQueue(disk.store);
    disk.fill();
    expect(await queue.add(op("a"))).toBe("storage");
  });

  it("format d'une version plus récente : conservé tel quel, rien n'est envoyé", async () => {
    const future = { schema: 2, operations: [{ x: 1 }] };
    const disk = memory(future);
    const queue = createWriteQueue(disk.store);
    expect(await queue.add(op("a"))).toBe("format");
    expect((await queue.flush(OWNER, recorder().send)).stopped).toBe("format");
    expect(disk.raw()).toEqual(future);
  });

  it("100 opérations", async () => {
    const queue = createWriteQueue(memory().store);
    for (let index = 0; index < 100; index += 1) await queue.add(op(`n${String(index)}`));
    expect((await queue.flush(OWNER, recorder().send)).sent).toBe(100);
  });
});
