// @vitest-environment jsdom
import { fireEvent, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { fr } from "@/i18n/locales/fr";

import { createFakeApi, json, me, problem, renderApp } from "./auth/fake-api";

const URL = "/api/v1/dashboard";
const zero = "0.0000";
const usd = {
  devise: "USD", ca_ht: "1500.0000", ca_ttc: "1740.0000", avoirs_ht: zero, avoirs_ttc: zero,
  ca_net_ht: "1500.0000", ca_net_ttc: "1740.0000", encaissements: "200.0000", nombre_factures: 2,
  nombre_avoirs: 0, nombre_paiements: 1,
  creances: { total: "1540.0000", echu: zero, nombre: 2, tranches: [{ code: "non_echu", montant: "1540.0000", nombre: 2 }] },
  mensuel: [{ mois: "2026-12", ca_net_ht: "1500.0000" }],
};

function dashboard(sales: Record<string, unknown> | null) {
  const base = { etat: "disponible", mis_a_jour_le: "2026-12-27T08:00:00Z", a_jour: true, incomplet: false, en_erreur: false, devises: [] };
  return json({
    entreprise: "acme",
    periode: { code: "mois", du: "2026-12-01", au: "2026-12-27" },
    ventes: sales === null ? null : { ...base, ...sales },
  });
}

function open(response: Response) {
  const api = createFakeApi();
  api.on("GET", "/api/v1/auth/me", json(me()));
  api.on("GET", URL, response);
  renderApp(api, "/");
  return api;
}

describe("tableau de bord", () => {
  it("affiche les chiffres du serveur et leur fraîcheur ; les périodes relisent", async () => {
    const api = open(dashboard({ devises: [usd] }));
    const block = await screen.findByRole("region", { name: "USD" });
    expect(within(block).getAllByText(/1\s?500,00/).length).toBeGreaterThan(0);
    expect(screen.getByText(/Chiffres mis à jour le/)).toBeDefined();
    fireEvent.click(screen.getByRole("button", { name: fr.dashboard.periods.annee }));
    await screen.findByRole("region", { name: "USD" });
    expect(api.callsTo("GET", URL)).toHaveLength(2);
  });

  it.each([
    ["non_disponible", fr.dashboard.unavailable],
    ["en_calcul", fr.dashboard.computing],
    ["disponible", fr.dashboard.empty],
  ])("distingue l'état %s, sans aucun montant inventé", async (etat, message) => {
    open(dashboard({ etat }));
    expect(await screen.findByText(message)).toBeDefined();
    expect(screen.queryByText(/\$|USD|CDF/)).toBeNull();
  });

  it("signale des chiffres incomplets ou en retard et propose d'actualiser", async () => {
    open(dashboard({ devises: [usd], incomplet: true, a_jour: false }));
    expect(await screen.findByText(fr.dashboard.incomplete)).toBeDefined();
    expect(screen.getByText(fr.dashboard.pending)).toBeDefined();
    expect(screen.getByRole("button", { name: fr.dashboard.refresh })).toBeDefined();
  });

  it("sans droit sur les ventes, rien n'est montré", async () => {
    const api = open(dashboard(null));
    await screen.findByRole("heading", { level: 1, name: fr.shell.home.title });
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(api.callsTo("GET", URL)).toHaveLength(1);
    expect(screen.queryByRole("heading", { name: fr.dashboard.sales })).toBeNull();
  });

  it("une panne est annoncée, sans chiffres", async () => {
    open(problem(403, "permission_denied"));
    expect(await screen.findByText(fr.dashboard.failed)).toBeDefined();
  });
});
