// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { createI18n } from "@/i18n";
import { en } from "@/i18n/locales/en";
import { fr } from "@/i18n/locales/fr";

import { LICENCE_CHANGED, signalWrites } from "../src/desktop/events";
import { LicenceBar, type LicenceStatus } from "../src/desktop/LicenceBar";

afterEach(() => {
  cleanup();
  window.localStorage.clear();
});

const valid: LicenceStatus = { write: true, reason: "ok" };
const expired: LicenceStatus = { write: false, reason: "expire" };

function setup(first: LicenceStatus = valid) {
  const invoke = vi.fn<(command: string) => Promise<unknown>>().mockResolvedValue(first);
  const i18n = createI18n();
  render(<LicenceBar invoke={invoke} i18n={i18n} />);
  return { invoke, i18n };
}
const calls = (invoke: ReturnType<typeof setup>["invoke"], count: number) =>
  waitFor(() => {
    expect(invoke).toHaveBeenCalledTimes(count);
  });
const fire = (name: string) =>
  act(() => {
    window.dispatchEvent(new Event(name));
    return Promise.resolve();
  });
const settle = (step: () => void) =>
  act(() => {
    step();
    return Promise.resolve();
  });
const click = () => fireEvent.click(screen.getByRole("button", { name: fr.desktop.check }));

describe("licence du bureau (J6c)", () => {
  it.each(["focus", LICENCE_CHANGED, "online"])("%s : revérifie auprès du serveur et met le bandeau à jour", async (name) => {
    const { invoke } = setup();
    await calls(invoke, 1);
    invoke.mockResolvedValue(expired);
    await fire(name);
    await screen.findByText(fr.desktop.licence.expire, { exact: false });
    expect(invoke.mock.calls).toEqual([["licence_sync"], ["licence_sync"]]);
  });

  it("aucun chevauchement : les demandes reçues pendant un appel en relancent un seul", async () => {
    let release: (value: LicenceStatus) => void = () => undefined;
    const invoke = vi.fn(() => new Promise<LicenceStatus>((resolve) => (release = resolve)));
    render(<LicenceBar invoke={invoke} i18n={createI18n()} />);
    await calls(invoke, 1);
    await fire("focus");
    await fire(LICENCE_CHANGED);
    await fire("focus");
    expect(invoke).toHaveBeenCalledTimes(1);
    await settle(() => {
      release(valid);
    });
    await calls(invoke, 2);
    await settle(() => {
      release(expired);
    });
    await screen.findByText(fr.desktop.licence.expire, { exact: false });
    expect(invoke).toHaveBeenCalledTimes(2);
  });

  it("serveur injoignable : dernier état gardé, aucune erreur, puis reprise", async () => {
    const { invoke } = setup(expired);
    await screen.findByText(fr.desktop.licence.expire, { exact: false });
    invoke.mockRejectedValueOnce(new Error("network"));
    await fire("focus");
    await calls(invoke, 2);
    expect(screen.getByText(fr.desktop.licence.expire, { exact: false })).toBeTruthy();
    expect(screen.queryByRole("alert")).toBeNull();
    invoke.mockResolvedValue(valid);
    await fire("focus");
    await waitFor(() => {
      expect(screen.queryByRole("status")).toBeNull();
    });
  });

  it("clic : « Licence valide » en français puis en anglais", async () => {
    const { invoke, i18n } = setup();
    await calls(invoke, 1);
    expect(screen.queryByText(fr.desktop.licence.ok)).toBeNull();
    click();
    await screen.findByText(fr.desktop.licence.ok);
    await act(async () => {
      await i18n.changeLanguage("en");
    });
    expect(screen.getByText(en.desktop.licence.ok)).toBeTruthy();
  });

  it("clic sans licence valide : la raison, pas de message de succès", async () => {
    const { invoke } = setup(expired);
    await calls(invoke, 1);
    click();
    await calls(invoke, 2);
    expect(screen.queryByText(fr.desktop.licence.ok)).toBeNull();
  });

  it.each([
    ["POST", 1],
    ["PUT", 1],
    ["PATCH", 1],
    ["DELETE", 1],
    ["GET", 0],
    ["HEAD", 0],
  ])("%s : %i signal après la réponse", async (method, count) => {
    const listener = vi.fn();
    window.addEventListener(LICENCE_CHANGED, listener);
    await signalWrites(() => Promise.resolve(new Response(null)))(new Request("http://localhost/api/v1/x", { method }));
    window.removeEventListener(LICENCE_CHANGED, listener);
    expect(listener).toHaveBeenCalledTimes(count);
  });
});
