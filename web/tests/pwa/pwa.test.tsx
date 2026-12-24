// @vitest-environment jsdom
import * as DropdownMenu from "@radix-ui/react-dropdown-menu";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { I18nextProvider } from "react-i18next";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { createI18n } from "@/i18n";
import { en } from "@/i18n/locales/en";
import { fr } from "@/i18n/locales/fr";
import { InstallMenuItem } from "@/pwa/InstallMenuItem";
import { installHint } from "@/pwa/platform";
import { PwaBanners } from "@/pwa/PwaBanners";
import { listenForInstall, resetPwaState, watchServiceWorker } from "@/pwa/store";

import "../dom-shims";
import { installMatchMedia } from "../dom-shims";

beforeEach(() => {
  installMatchMedia(false); // pas « standalone »
  resetPwaState();
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const menu = (language: "fr" | "en") =>
  render(
    <I18nextProvider i18n={createI18n(language)}>
      <DropdownMenu.Root open>
        <DropdownMenu.Trigger />
        <DropdownMenu.Content>
          <InstallMenuItem />
        </DropdownMenu.Content>
      </DropdownMenu.Root>
    </I18nextProvider>,
  );

const banners = (language: "fr" | "en") =>
  render(
    <I18nextProvider i18n={createI18n(language)}>
      <PwaBanners />
    </I18nextProvider>,
  );

describe("installation selon la capacité", () => {
  it.each([["fr", fr], ["en", en]] as const)("sans invite : message clair (%s)", (language, text) => {
    menu(language);
    fireEvent.click(screen.getByRole("menuitem", { name: text.pwa.install.action }));
    expect(screen.getByRole("status").textContent).toBe(text.pwa.install.unsupported);
  });

  it("avec invite : ouvre la fenêtre du navigateur", () => {
    listenForInstall(window);
    const prompt = vi.fn(() => Promise.resolve());
    act(() => {
      window.dispatchEvent(Object.assign(new Event("beforeinstallprompt"), { prompt }));
    });
    menu("fr");
    fireEvent.click(screen.getByRole("menuitem", { name: fr.pwa.install.action }));
    expect(prompt).toHaveBeenCalledOnce();
  });

  it("Safari : reconnaît le Dock et l'écran d'accueil", () => {
    expect(installHint("Mozilla/5.0 (Macintosh) Version/18.0 Safari/605.1.15", 0)).toBe("macSafari");
    expect(installHint("Mozilla/5.0 (iPhone) Version/18.0 Safari/604.1", 5)).toBe("ios");
  });
});

describe("bandeaux", () => {
  it.each([["fr", fr], ["en", en]] as const)("hors ligne (%s)", (language, text) => {
    vi.spyOn(navigator, "onLine", "get").mockReturnValue(false);
    banners(language);
    expect(screen.getByText(text.pwa.offline)).toBeDefined();
  });

  it("nouvelle version : aucun rechargement sans clic", async () => {
    const waiting = { postMessage: vi.fn() };
    const registration = Object.assign(new EventTarget(), { waiting, installing: null, update: vi.fn() });
    const container = Object.assign(new EventTarget(), {
      controller: {},
      register: () => Promise.resolve(registration),
    });
    const reload = vi.fn();
    await watchServiceWorker(container as unknown as ServiceWorkerContainer, reload);
    banners("fr");
    expect(reload).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: fr.pwa.update.action }));
    expect(waiting.postMessage).toHaveBeenCalledWith("skip-waiting");
    expect(reload).not.toHaveBeenCalled();
    container.dispatchEvent(new Event("controllerchange"));
    expect(reload).toHaveBeenCalledOnce();
  });
});
