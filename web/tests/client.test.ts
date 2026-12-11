import { describe, expect, it, vi } from "vitest";

import { createApiClient } from "@/api/client";
import {
  idempotencyHeaders,
  ifMatchHeaders,
  newIdempotencyKey,
  versionFromEtag,
} from "@/api/concurrency";
import { ApiProblem } from "@/api/problem";
import { shouldRetry } from "@/app/query";

const BASE = "http://vorpal.test";

function json(body: unknown, status = 200, type = "application/json"): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": type } });
}

function setup(respond: () => Promise<Response>, onSessionExpired = vi.fn()) {
  const seen: Request[] = [];
  const api = createApiClient({
    baseUrl: BASE,
    onSessionExpired,
    fetch: (request) => {
      seen.push(request);
      return respond();
    },
  });
  return { api, seen, onSessionExpired };
}

describe("client de l'API", () => {
  it("envoie les cookies, sans jeton CSRF sur une lecture", async () => {
    const { api, seen } = setup(() => Promise.resolve(json({ status: "ok" })));
    api.csrf.set("jeton");
    await api.http.GET("/healthz");
    expect(seen[0]?.url).toBe(`${BASE}/healthz`);
    expect(seen[0]?.credentials).toBe("include");
    expect(seen[0]?.headers.has("X-CSRF-Token")).toBe(false);
  });

  it("ajoute CSRF, If-Match et Idempotency-Key sur une écriture", async () => {
    const { api, seen } = setup(() => Promise.resolve(new Response(null, { status: 204 })));
    api.csrf.set("jeton");
    await api.http.POST("/api/v1/auth/logout", {
      headers: { ...ifMatchHeaders(3), ...idempotencyHeaders("cle-1") },
    });
    expect(seen[0]?.headers.get("X-CSRF-Token")).toBe("jeton");
    expect(seen[0]?.headers.get("If-Match")).toBe('"v3"');
    expect(seen[0]?.headers.get("Idempotency-Key")).toBe("cle-1");
  });

  it("lève les erreurs problem+json avec leur code et leurs extensions", async () => {
    const body = { code: "permission_denied", request_id: "r1", permission: "ventes.view" };
    const { api, onSessionExpired } = setup(() =>
      Promise.resolve(json(body, 403, "application/problem+json")),
    );
    const error = await api.http.GET("/api/v1/auth/me").catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiProblem);
    expect(error).toMatchObject({ status: 403, code: "permission_denied", requestId: "r1" });
    expect((error as ApiProblem).extensions.permission).toBe("ventes.view");
    expect(onSessionExpired).not.toHaveBeenCalled();
  });

  it("signale la session expirée et oublie le jeton CSRF", async () => {
    const { api, onSessionExpired } = setup(() =>
      Promise.resolve(json({ code: "session_expired" }, 401)),
    );
    api.csrf.set("jeton");
    await expect(api.http.GET("/api/v1/auth/me")).rejects.toMatchObject({ status: 401 });
    expect(onSessionExpired).toHaveBeenCalledOnce();
    expect(api.csrf.get()).toBeNull();
  });

  it("supporte une réponse d'erreur non conforme (proxy, HTML)", async () => {
    const { api } = setup(() => Promise.resolve(new Response("<html>", { status: 502 })));
    await expect(api.http.GET("/healthz")).rejects.toMatchObject({
      status: 502,
      code: "unexpected_response",
    });
  });

  it("transforme une panne réseau en network_error", async () => {
    const { api } = setup(() => Promise.reject(new TypeError("fetch failed")));
    await expect(api.http.GET("/healthz")).rejects.toMatchObject({ code: "network_error" });
  });

  it("laisse passer une annulation", async () => {
    const { api } = setup(() => Promise.reject(new DOMException("stop", "AbortError")));
    await expect(api.http.GET("/healthz")).rejects.toMatchObject({ name: "AbortError" });
  });
});

describe("concurrence et reprises", () => {
  it("lit la version d'un ETag et refuse les formes invalides", () => {
    expect(versionFromEtag('"v12"')).toBe(12);
    for (const bad of [null, "v1", '"v0"', 'W/"v1"', '"12"']) {
      expect(versionFromEtag(bad)).toBeNull();
    }
    expect(() => ifMatchHeaders(0)).toThrow(RangeError);
    expect(newIdempotencyKey()).toMatch(/^[0-9a-f-]{36}$/);
  });

  it("ne réessaie pas les erreurs 4xx", () => {
    expect(shouldRetry(0, new ApiProblem(404, "not_found"))).toBe(false);
    expect(shouldRetry(0, new ApiProblem(503, "service_unavailable"))).toBe(true);
    expect(shouldRetry(2, new ApiProblem(0, "network_error"))).toBe(false);
  });
});
