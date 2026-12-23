// @vitest-environment jsdom
import { QueryClient } from "@tanstack/react-query";
import { describe, expect, it, vi } from "vitest";

import { createApiClient } from "@/api/client";
import { sessionViewStore } from "@/components/data-table";
import { signOutLocally } from "@/features/auth/session/actions";
import { SESSION_KEY, type SessionState } from "@/features/auth/session/state";

import { COMPANIES, me } from "../auth/fake-api";

describe("déconnexion (C-12)", () => {
  it("efface les vues de chaque entreprise de l'utilisateur, une seule fois", () => {
    const clear = vi.spyOn(sessionViewStore, "clear").mockResolvedValue();
    const queryClient = new QueryClient();
    const state: SessionState = { status: "authenticated", me: me({ entreprises: [COMPANIES.ACME, COMPANIES.BETA] }) };
    queryClient.setQueryData(SESSION_KEY, state);
    const api = createApiClient({ baseUrl: "http://localhost" });
    signOutLocally(queryClient, api, "expired");
    signOutLocally(queryClient, api, "expired");
    expect(clear.mock.calls.map(([who]) => who)).toEqual([
      { entreprise: "c1", utilisateur: "u1" },
      { entreprise: "c2", utilisateur: "u1" },
    ]);
  });
});
