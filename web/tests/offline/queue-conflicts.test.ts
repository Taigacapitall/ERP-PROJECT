// @vitest-environment jsdom
// J3b : un test par conflit (réponses simulées), correction, abandon, purge, cloisonnement, état du serveur.
import { createWriteQueue, SENT_KEEP_MS, type NewOperation, type QueueStore } from "@vorpal/offline-core";
import { describe, expect, it } from "vitest";

import { createApiClient } from "@/api/client";
import { codeMessage, fields, ownedBy, withField } from "@/offline/queue/fields";
import { createSender } from "@/offline/queue/sender";
import { readServerState } from "@/offline/queue/readServerState";

import { createFakeApi, json, problem } from "../auth/fake-api";

const OWNER = { userId: "u1", companyId: "c1" };
const ID = "10000000-0000-4000-8000-000000000099";
const CUSTOMER = "10000000-0000-4000-8000-000000000010";

function memory() {
  let value: unknown;
  const store: QueueStore = {
    read: () => Promise.resolve(value),
    update: (change) => {
      value = change(value);
      return Promise.resolve();
    },
  };
  return store;
}

function setup(now?: () => number) {
  const fake = createFakeApi();
  const calls: string[] = [];
  const api = createApiClient({
    baseUrl: "http://test.local",
    fetch: (request) => {
      calls.push(`${request.method} ${new URL(request.url).pathname}`);
      return fake.fetch(request);
    },
  });
  const queue = createWriteQueue(memory(), now ? { now } : {});
  const send = createSender(api, () => true);
  return { fake, api, calls, queue, flush: () => queue.flush(OWNER, send) };
}

const op = (over: Partial<NewOperation> = {}): NewOperation => ({
  kind: "payment.create",
  entityId: ID,
  idempotencyKey: "cle-1",
  owner: OWNER,
  body: { customer_id: CUSTOMER, amount: "10.00", currency: "USD", method: "CASH" },
  label: "Alpha",
  sent: false,
  ...over,
});
const draft = op({ kind: "invoice.draft", body: { customer_id: CUSTOMER, due_date: "2026-12-31", lines: [] } });

describe("conflits (J3b-1) : aucune saisie perdue", () => {
  it.each([
    ["422 saisie invalide", 422, "validation_error", op()],
    ["409 conflit d'état", 409, "sales_conflict_error", op()],
    ["412 version dépassée", 412, "version_conflict", op()],
    ["client désactivé", 409, "sales_conflict_error", draft],
    ["client absent (paiement)", 404, "sales_not_found_error", op()],
    ["client absent (brouillon)", 422, "sales_validation_error", draft],
    ["facture déjà payée", 409, "sales_conflict_error", op({ body: { customer_id: CUSTOMER, amount: "1.00", allocations: [{ invoice_id: ID, amount: "1.00" }] } })],
    ["identifiant déjà utilisé, illisible", 409, "duplicate_id", op()],
    ["droits retirés", 403, "permission_denied", op()],
  ])("%s : « à revoir », saisie gardée, message traduit", async (_name, status, code, input) => {
    const { fake, queue, flush } = setup();
    const path = input.kind === "payment.create" ? "/api/v1/payments" : "/api/v1/invoices";
    fake.on("POST", path, problem(status, code));
    await queue.add(input);
    await flush();
    const view = await queue.view();
    expect(view.operations[0]).toMatchObject({ status: "review", problem: { status, code }, body: input.body });
    expect(view.history.at(-1)).toMatchObject({ event: "refused", code, body: input.body });
    const translated = codeMessage(code, ((key: string) => key) as never);
    expect(translated).not.toBe("queue.codes.other");
  });

  it("identifiant déjà utilisé et lisible : c'est notre envoi, noté « envoyée »", async () => {
    const { fake, queue, flush } = setup();
    fake.on("POST", "/api/v1/payments", problem(409, "duplicate_id"));
    fake.on("GET", `/api/v1/payments/${ID}`, json({}));
    await queue.add(op());
    await flush();
    expect((await queue.view()).history.at(-1)?.event).toBe("sent");
  });

  it("abonnement en lecture seule : envoi suspendu, l'opération reste en attente", async () => {
    const { fake, queue, flush } = setup();
    fake.on("POST", "/api/v1/payments", problem(403, "subscription_read_only"));
    await queue.add(op());
    expect((await flush()).stopped).toBe("blocked");
    expect((await queue.view()).operations[0]?.status).toBe("pending");
  });

  it("dépendance échouée : le paiement n'est pas envoyé ; abandonner le client le passe « à revoir »", async () => {
    const { fake, calls, queue, flush } = setup();
    fake.on("POST", "/api/v1/customers", problem(422, "validation_error"));
    await queue.add(op({ kind: "customer.create", entityId: CUSTOMER, body: { name: "Alpha" } }));
    await queue.add(op());
    await flush();
    expect(calls).not.toContain("POST /api/v1/payments");
    await queue.discard(CUSTOMER);
    const view = await queue.view();
    expect(view.operations).toMatchObject([{ entityId: ID, status: "review", problem: { code: "dependency_removed" } }]);
    expect(view.history.map((entry) => entry.event)).toEqual(["queued", "queued", "sending", "refused", "discarded", "refused"]);
    expect(view.history[4]?.body).toEqual({ name: "Alpha" });
  });
});

describe("correction (J3b-2)", () => {
  async function refused() {
    const context = setup();
    context.fake.on("POST", "/api/v1/payments", problem(422, "validation_error"));
    await context.queue.add(op());
    await context.flush();
    return context;
  }
  const corrected = { customer_id: CUSTOMER, amount: "8.00", currency: "USD", method: "CASH" };

  it("nouvelle clé, envoi réel, puis « envoyée » avec la saisie corrigée", async () => {
    const { fake, calls, queue, flush } = await refused();
    fake.on("POST", "/api/v1/payments", json({}));
    expect(await queue.correct(ID, corrected, "cle-2")).toBe("ok");
    expect((await queue.view()).operations[0]).toMatchObject({ idempotencyKey: "cle-2", corrected: true, status: "pending" });
    calls.length = 0;
    await flush();
    expect(calls).toEqual(["POST /api/v1/payments"]);
    const { history } = await queue.view();
    expect(history.slice(-3).map((entry) => entry.event)).toEqual(["corrected", "sending", "sent"]);
    expect(history.at(-1)?.body).toEqual(corrected);
  });

  it("élément déjà présent sur le serveur : la correction n'est JAMAIS annoncée envoyée", async () => {
    const { fake, queue, flush } = await refused();
    fake.on("GET", `/api/v1/payments/${ID}`, json({}));
    fake.on("POST", "/api/v1/payments", problem(409, "duplicate_id"));
    await queue.correct(ID, corrected, "cle-2");
    await flush();
    const view = await queue.view();
    expect(view.operations[0]).toMatchObject({ status: "review", problem: { code: "already_on_server" }, body: corrected });
    expect(view.history.map((entry) => entry.event)).not.toContain("sent");
  });

  it("périmée (autre onglet) ou champ interdit : rien n'est écrit ni journalisé", async () => {
    const { queue } = await refused();
    expect(await queue.correct(ID, { number: "F-1" }, "k")).toBe("forbidden");
    await queue.retry(ID);
    const before = (await queue.view()).history.length;
    expect(await queue.correct(ID, corrected, "k")).toBe("stale");
    expect(await queue.retry("inconnu")).toBe("stale");
    expect((await queue.view()).history).toHaveLength(before);
  });

  it("les nombres restent des nombres et les identifiants ne sont pas proposés", () => {
    const body = { customer_id: CUSTOMER, payment_terms_days: 30, lines: [{ quantity: "2" }] };
    expect(fields(body).map(([path]) => path)).toEqual(["payment_terms_days", "lines.0.quantity"]);
    expect(withField(body, ["payment_terms_days"], "45")).toMatchObject({ payment_terms_days: 45 });
    expect(withField(body, ["lines", "0", "quantity"], "3")).toMatchObject({ lines: [{ quantity: "3" }] });
  });
});

describe("historique, purge, cloisonnement", () => {
  it("abandon pendant l'envoi : le journal dit aussi que le serveur l'a reçue", async () => {
    const { queue } = setup();
    await queue.add(op());
    await queue.flush(OWNER, async () => {
      await queue.discard(ID);
      return { type: "done" };
    });
    expect((await queue.view()).history.map((entry) => entry.event)).toEqual(["queued", "sending", "discarded", "sent"]);
  });

  it("purge : une réussite disparaît après 30 jours, un abandon reste", async () => {
    let clock = 1000;
    const { fake, queue, flush } = setup(() => clock);
    fake.on("POST", "/api/v1/payments", json({}));
    await queue.add(op());
    await flush();
    await queue.add(op({ entityId: "abandon" }));
    await queue.discard("abandon");
    clock += SENT_KEEP_MS + 1;
    await queue.add(op({ entityId: "neuf" }));
    expect((await queue.view()).history.map((entry) => entry.entityId)).toEqual(["abandon", "abandon", "neuf"]);
  });

  it("cloisonnement : ni l'autre personne ni l'autre entreprise", async () => {
    const { queue } = setup();
    await queue.add(op());
    await queue.add(op({ entityId: "autre-personne", owner: { userId: "u2", companyId: "c1" } }));
    await queue.add(op({ entityId: "autre-entreprise", owner: { userId: "u1", companyId: "c2" } }));
    const { history, operations } = await queue.view();
    expect(history.filter(ownedBy(OWNER)).map((entry) => entry.entityId)).toEqual([ID]);
    expect(operations.filter(ownedBy(OWNER))).toHaveLength(1);
    expect(history.filter(ownedBy(null))).toHaveLength(0);
  });
});

describe("état du serveur (J3b-4)", () => {
  const item = { ...draft, createdAt: 0, status: "review" as const, attempts: 0, nextAttemptAt: 0, problem: null };

  it("absent, interdit ou illisible : dit tel quel", async () => {
    const { fake, api } = setup();
    fake.on("GET", `/api/v1/customers/${CUSTOMER}`, problem(403, "permission_denied"));
    fake.on("GET", `/api/v1/invoices/${ID}`, problem(404, "sales_not_found_error"));
    expect((await readServerState(api, item)).map((part) => part.state)).toEqual(["absent", "forbidden"]);
    fake.on("GET", `/api/v1/invoices/${ID}`, problem(503, "maintenance"));
    expect((await readServerState(api, item))[0]?.state).toBe("unavailable");
  });
});
