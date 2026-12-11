// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { createMemoryRouter } from "react-router";
import { afterEach, beforeEach, describe, expect, it } from "vitest";

import { createApiClient } from "@/api/client";
import { App } from "@/app/App";
import { createQueryClient } from "@/app/query";
import { routes } from "@/app/routes";
import { createI18n } from "@/i18n";
import { en } from "@/i18n/locales/en";
import { fr } from "@/i18n/locales/fr";

const healthy = () => Promise.resolve(new Response('{"status":"ok"}', { status: 200 }));

function start(path = "/", respond: () => Promise<Response> = healthy) {
  render(
    <App
      api={createApiClient({ fetch: respond })}
      queryClient={createQueryClient()}
      i18n={createI18n()}
      router={createMemoryRouter(routes, { initialEntries: [path] })}
    />,
  );
}

beforeEach(() => {
  window.localStorage.clear();
});
afterEach(cleanup);

describe("application", () => {
  it("démarre en français et appelle l'API", async () => {
    start();
    expect(screen.getByRole("heading", { level: 1, name: fr.demo.title })).toBeDefined();
    expect(document.documentElement.lang).toBe("fr");
    expect(await screen.findByText(fr.status.ok)).toBeDefined();
  });

  it("passe en anglais et mémorise le choix", async () => {
    start();
    fireEvent.click(screen.getByRole("button", { name: en.language.en }));
    expect(await screen.findByRole("heading", { level: 1, name: en.demo.title })).toBeDefined();
    expect(document.documentElement.lang).toBe("en");
    expect(window.localStorage.getItem("vorpal.lang")).toBe("en");
    cleanup();
    start();
    expect(screen.getByRole("heading", { level: 1, name: en.demo.title })).toBeDefined();
  });

  it("affiche une erreur traduite quand l'API est injoignable", async () => {
    start("/", () => Promise.reject(new TypeError("fetch failed")));
    expect(await screen.findByText(fr.errors.codes.network_error)).toBeDefined();
    expect(screen.queryByText(/fetch failed/)).toBeNull();
  });

  it("affiche une page 404 traduite", () => {
    start("/inconnue");
    expect(screen.getByRole("heading", { name: fr.notFound.title })).toBeDefined();
  });
});
