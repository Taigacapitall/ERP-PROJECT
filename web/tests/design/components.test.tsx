// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import type { ReactElement } from "react";
import { I18nextProvider } from "react-i18next";
import { afterEach, describe, expect, it, vi } from "vitest";

import { BarChart } from "@/components/ui/bar-chart";
import { FilterGroup } from "@/components/ui/filter-group";
import { Notification } from "@/components/ui/notification";
import { Progress } from "@/components/ui/progress";
import { Switch } from "@/components/ui/switch";
import { TextField } from "@/features/ventes/components/fields";
import { createI18n, type Language } from "@/i18n";
import { en } from "@/i18n/locales/en";
import { fr } from "@/i18n/locales/fr";

afterEach(cleanup);

const show = (element: ReactElement, language: Language = "fr") =>
  render(<I18nextProvider i18n={createI18n(language)}>{element}</I18nextProvider>);

describe.each([["fr", fr], ["en", en]] as const)("composants E6 (%s)", (language, text) => {
  it.each(["success", "error", "warning", "pending"] as const)("état %s : son mot est écrit", (tone) => {
    show(<Notification tone={tone} message="x" />, language);
    const box = screen.getByRole(tone === "error" ? "alert" : "status");
    expect(box.textContent).toContain(text.ds.tone[tone]);
  });

  it("interrupteur : état annoncé et écrit", () => {
    const change = vi.fn();
    show(<Switch label="a" checked={false} onChange={change} />, language);
    const control = screen.getByRole("switch", { name: "a" });
    expect(control.getAttribute("aria-checked")).toBe("false");
    expect(screen.getByText(text.ds.switch.off)).toBeDefined();
    fireEvent.click(control);
    expect(change).toHaveBeenCalledWith(true);
  });

  it("graphique : une donnée absente n'est pas un zéro", () => {
    const { container } = show(<BarChart label="g" bars={[{ label: "a", value: null, text: "" }]} />, language);
    expect(screen.getByText(text.ds.chart.missing)).toBeDefined();
    expect(container.querySelector("rect")).toBeNull();
  });
});

describe("composants E6", () => {
  it("filtre : un seul choix marqué", () => {
    const select = vi.fn();
    show(<FilterGroup label="f" options={[{ id: "a", label: "A" }, { id: "b", label: "B" }]} selected="a" onSelect={select} />);
    expect(screen.getByRole("button", { name: "A" }).getAttribute("aria-pressed")).toBe("true");
    fireEvent.click(screen.getByRole("button", { name: "B" }));
    expect(select).toHaveBeenCalledWith("b");
  });

  it("progression : libellée, avec sa valeur en texte", () => {
    show(<Progress label="p" value={1} max={2} text="1 / 2" />);
    expect(screen.getByLabelText("p").getAttribute("value")).toBe("1");
    expect(screen.getByText("1 / 2")).toBeDefined();
  });

  it("champ en erreur : annoncé et relié", () => {
    show(<TextField label="c" error="e" />);
    expect(screen.getByLabelText("c").getAttribute("aria-invalid")).toBe("true");
    expect(screen.getByRole("alert").textContent).toContain("e");
  });
});
