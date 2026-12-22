export const DISPLAY_STATES = ["draft", "issued", "paid", "overdue", "cancelled", "credit_note", "rejected"] as const;
export type DisplayState = (typeof DISPLAY_STATES)[number];
export type PillState = DisplayState | "active" | "inactive";
export type PillVariant = "solid" | "outline" | "alert" | "dashed" | "muted" | "struck";

export interface StateStyle {
  readonly variant: PillVariant;
  readonly labelKey: `ventes.state.${PillState}`;
  /** Repère textuel en plus du libellé (jamais la couleur seule). */
  readonly icon?: "alert";
}

const STYLES: Readonly<Record<PillState, StateStyle>> = {
  draft: { variant: "dashed", labelKey: "ventes.state.draft" },
  issued: { variant: "outline", labelKey: "ventes.state.issued" },
  paid: { variant: "solid", labelKey: "ventes.state.paid" },
  overdue: { variant: "alert", labelKey: "ventes.state.overdue", icon: "alert" },
  cancelled: { variant: "struck", labelKey: "ventes.state.cancelled" },
  credit_note: { variant: "muted", labelKey: "ventes.state.credit_note" },
  rejected: { variant: "dashed", labelKey: "ventes.state.rejected", icon: "alert" },
  active: { variant: "outline", labelKey: "ventes.state.active" },
  inactive: { variant: "muted", labelKey: "ventes.state.inactive" },
};

export function stateStyle(state: PillState): StateStyle {
  return STYLES[state];
}

export function isDisplayState(value: string): value is DisplayState {
  return DISPLAY_STATES.some((state) => state === value);
}

/** `display_state` du serveur → pilule ; `null` pour une valeur inconnue (rien n'est deviné, R4). */
export function invoiceStatePill(displayState: string): StateStyle | null {
  return isDisplayState(displayState) ? STYLES[displayState] : null;
}
