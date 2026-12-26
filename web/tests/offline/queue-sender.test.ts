// @vitest-environment jsdom
import type { Operation } from "@vorpal/offline-core";
import { describe, expect, it } from "vitest";

import { createApiClient } from "@/api/client";
import { createSender } from "@/offline/queue/sender";

import { createFakeApi, json, problem } from "../auth/fake-api";

const ID = "10000000-0000-4000-8000-000000000099";
const operation = (over: Partial<Operation> = {}): Operation => ({
  kind: "customer.create",
  entityId: ID,
  idempotencyKey: "cle",
  owner: { userId: "u", companyId: "c" },
  createdAt: 0,
  body: { name: "Alpha" },
  label: "Alpha",
  sent: false,
  status: "pending",
  attempts: 0,
  nextAttemptAt: 0,
  problem: null,
  ...over,
});

function setup(valid = true) {
  const fake = createFakeApi();
  const calls: string[] = [];
  const api = createApiClient({
    baseUrl: "http://test.local",
    fetch: (request) => {
      calls.push(`${request.method} ${new URL(request.url).pathname}`);
      return fake.fetch(request);
    },
  });
  return { fake, calls, send: createSender(api, () => valid) };
}

describe("envoi d'une opération (J2)", () => {
  it("premier envoi : un seul POST", async () => {
    const { fake, calls, send } = setup();
    fake.on("POST", "/api/v1/customers", json({}));
    expect(await send(operation())).toEqual({ type: "done" });
    expect(calls).toEqual(["POST /api/v1/customers"]);
  });

  it("déjà reçue (réponse perdue) : lue par identifiant, pas de second POST", async () => {
    const { fake, calls, send } = setup();
    fake.on("GET", `/api/v1/customers/${ID}`, json({}));
    expect(await send(operation({ sent: true }))).toEqual({ type: "done" });
    expect(calls).toEqual([`GET /api/v1/customers/${ID}`]);
  });

  it.each([
    [422, "validation_error", "refused"],
    [401, "session_required", "pause"],
    [403, "csrf_failed", "pause"],
    [403, "subscription_read_only", "pause"],
    [503, "maintenance", "retry"],
    [500, "internal_error", "retry"],
    [429, "too_many_requests", "retry"],
  ])("%s %s → %s", async (status, code, type) => {
    const { fake, send } = setup();
    fake.on("POST", "/api/v1/customers", problem(status, code));
    fake.on("GET", `/api/v1/customers/${ID}`, problem(404, "not_found"));
    expect((await send(operation())).type).toBe(type);
  });

  it("session changée : rien n'est envoyé", async () => {
    const { calls, send } = setup(false);
    expect(await send(operation())).toEqual({ type: "pause", reason: "auth" });
    expect(calls).toEqual([]);
  });
});
