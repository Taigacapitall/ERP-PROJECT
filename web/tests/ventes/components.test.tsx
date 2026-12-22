// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { useState } from "react";
import { afterEach, describe, expect, it } from "vitest";

import { ConfirmDialog } from "@/features/ventes/components/ConfirmDialog";
import { ReadOnlyBanner } from "@/features/ventes/components/ReadOnlyBanner";
import { StatusPill } from "@/features/ventes/components/StatusPill";

import "../dom-shims";
import { harness } from "./harness";

afterEach(cleanup);

function Opener() {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button type="button" onClick={() => { setOpen(true); }}>
        ouvrir
      </button>
      <ConfirmDialog
        open={open}
        title="titre"
        description="description"
        confirmLabel="valider"
        onConfirm={() => { setOpen(false); }}
        onCancel={() => { setOpen(false); }}
      />
    </>
  );
}

describe("composants", () => {
  it("ferme avec Échap et rend le focus", async () => {
    const { wrapper } = harness();
    render(<Opener />, { wrapper });
    const button = screen.getByText("ouvrir");
    button.focus();
    fireEvent.click(button);
    const dialog = await screen.findByRole("dialog");
    fireEvent.keyDown(dialog, { key: "Escape" });
    await waitFor(() => { expect(screen.queryByRole("dialog")).toBeNull(); });
    await waitFor(() => { expect(document.activeElement).toBe(button); });
  });

  it("affiche le repère « ! » d'une facture en retard, et aucun bandeau sans lecture seule", () => {
    const { wrapper } = harness();
    const { container } = render(
      <>
        <StatusPill state="overdue" />
        <ReadOnlyBanner />
      </>,
      { wrapper },
    );
    expect(container.textContent).toBe("!En retard");
  });
});
