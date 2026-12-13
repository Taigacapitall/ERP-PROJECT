// @vitest-environment jsdom
import { cleanup, fireEvent, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";

import { en } from "@/i18n/locales/en";
import { fr } from "@/i18n/locales/fr";

import { createFakeApi, json, problem, renderApp, type FakeApi } from "./auth/fake-api";

let api: FakeApi;

beforeEach(() => {
  window.localStorage.clear();
  api = createFakeApi();
  api.on("GET", "/api/v1/auth/me", problem(401, "session_required"));
  api.on("GET", "/healthz", json({ status: "ok" }));
});
afterEach(cleanup);

describe("page de vérification du socle (développement seulement)", () => {
  it("démarre en français et appelle l'API", async () => {
    renderApp(api, "/design");
    expect(await screen.findByRole("heading", { level: 1, name: fr.demo.title })).toBeDefined();
    expect(document.documentElement.lang).toBe("fr");
    expect(await screen.findByText(fr.status.ok)).toBeDefined();
  });

  it("passe en anglais et mémorise le choix", async () => {
    renderApp(api, "/design");
    fireEvent.click(await screen.findByRole("button", { name: en.language.en }));
    expect(await screen.findByRole("heading", { level: 1, name: en.demo.title })).toBeDefined();
    expect(document.documentElement.lang).toBe("en");
    expect(window.localStorage.getItem("vorpal.lang")).toBe("en");
    renderApp(api, "/design", "en");
    expect(await screen.findByRole("heading", { level: 1, name: en.demo.title })).toBeDefined();
  });

  it("affiche une erreur traduite quand l'API est injoignable", async () => {
    api.on("GET", "/healthz", () => {
      throw new TypeError("fetch failed");
    });
    renderApp(api, "/design");
    expect(await screen.findByText(fr.errors.codes.network_error)).toBeDefined();
    expect(screen.queryByText(/fetch failed/)).toBeNull();
  });
});

describe("pages d'erreur", () => {
  it("affiche une page 404 traduite", async () => {
    renderApp(api, "/inconnue");
    expect(await screen.findByRole("heading", { name: fr.notFound.title })).toBeDefined();
  });
});
