import { act, fireEvent, screen, within } from "@testing-library/react";

import { fr } from "@/i18n/locales/fr";

/** Ouvre un menu Radix (déclenché au clavier : jsdom ne sait pas simuler le pointeur comme un navigateur). */
export async function openMenu(trigger: HTMLElement): Promise<HTMLElement> {
  act(() => {
    trigger.focus();
    fireEvent.keyDown(trigger, { key: "Enter" });
  });
  return screen.findByRole("menu");
}

export function profileButton(): HTMLElement {
  return screen.getByRole("button", { name: /^Profil : / });
}

export async function signOutFromMenu(): Promise<void> {
  const menu = await openMenu(profileButton());
  fireEvent.click(within(menu).getByRole("menuitem", { name: fr.shell.profile.signOut }));
}

export function companyButton(): HTMLElement {
  return screen.getByRole("button", { name: /^Entreprise : / });
}
