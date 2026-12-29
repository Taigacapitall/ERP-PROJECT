// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { DgiScreen } from "@/features/dgi/DgiScreen";
import { fr } from "@/i18n/locales/fr";

import { json } from "./auth/fake-api";
import { harness } from "./ventes/harness";

afterEach(cleanup);

const rejected = {
  serial_number: "FAC-2026-000002", status: "REJECTED", attempts: 1, error_code: "SIMULATED_REJECTION",
  simulation_code: null, updated_at: "2026-12-29T10:00:00Z", next_attempt_at: null, simulator: true,
};
const PATH = "/api/v1/dgi/entries";

describe("simulateur DGI", () => {
  it("mention visible, code stable et motif traduit ; aucune action sans dgi.certify", async () => {
    const viewer = harness({ permissions: ["dgi.view"] });
    viewer.api.on("GET", PATH, json({ simulator: true, items: [rejected] }));
    render(<DgiScreen />, { wrapper: viewer.wrapper });
    expect(await screen.findByText(/SIMULATED_REJECTION/)).toBeTruthy();
    expect(screen.getByText(fr.dgi.banner)).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Relancer/ })).toBeNull();
    expect(screen.queryByRole("button", { name: fr.dgi.submit })).toBeNull();
  });

  it("relance avec une clé d'idempotence", async () => {
    const certifier = harness({ permissions: ["dgi.view", "dgi.certify"] });
    certifier.api.on("GET", PATH, json({ simulator: true, items: [rejected] }));
    certifier.api.on("GET", "/api/v1/invoices", json({ items: [], next_cursor: null, has_more: false }));
    certifier.api.on("POST", `${PATH}/FAC-2026-000002/retry`, json({ ...rejected, status: "CERTIFIED" }));
    render(<DgiScreen />, { wrapper: certifier.wrapper });
    fireEvent.click(await screen.findByRole("button", { name: "Relancer FAC-2026-000002" }));
    await waitFor(() => { expect(certifier.api.callsTo("POST", `${PATH}/FAC-2026-000002/retry`)).toHaveLength(1); });
    expect(certifier.api.callsTo("POST", `${PATH}/FAC-2026-000002/retry`)[0]?.headers.get("Idempotency-Key")).toBeTruthy();
  });
});
