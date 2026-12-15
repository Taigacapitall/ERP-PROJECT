import { createHmac } from "node:crypto";
import { readFileSync } from "node:fs";

import { expect, type Page } from "@playwright/test";

import { fr } from "../src/i18n/locales/fr";

import { CREDENTIALS_FILE } from "./global-setup";

export { fr };

export interface DevUser {
  readonly email: string;
  readonly password: string;
  readonly totp_secret: string | null;
}

export function user(key: string): DevUser {
  const file = JSON.parse(readFileSync(CREDENTIALS_FILE, "utf8")) as { users: Record<string, DevUser> };
  const found = file.users[key];
  if (found === undefined) {
    throw new Error(`compte de développement inconnu : ${key}`);
  }
  return found;
}

const BASE32 = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";

/** Code TOTP (RFC 6238, SHA-1, 6 chiffres, pas de 30 s) calculé comme le ferait une application d'authentification. */
export function totpCode(secret: string, atMs = Date.now()): string {
  let bits = "";
  for (const char of secret.replace(/=+$/, "").toUpperCase()) {
    bits += BASE32.indexOf(char).toString(2).padStart(5, "0");
  }
  const key = Buffer.from(bits.match(/.{8}/g)?.map((byte) => parseInt(byte, 2)) ?? []);
  const counter = Buffer.alloc(8);
  counter.writeBigUInt64BE(BigInt(Math.floor(atMs / 1000 / 30)));
  const digest = createHmac("sha1", key).update(counter).digest();
  const offset = (digest[digest.length - 1] ?? 0) & 0x0f;
  const value = digest.readUInt32BE(offset) & 0x7fffffff;
  return String(value % 1_000_000).padStart(6, "0");
}

export async function fillCredentials(page: Page, email: string, password: string): Promise<void> {
  await page.getByLabel(fr.auth.login.identifier).fill(email);
  await page.getByLabel(fr.auth.login.password, { exact: true }).fill(password);
  await page.getByRole("button", { name: fr.auth.login.submit }).click();
}

export async function signInWithEnter(page: Page, key: string): Promise<void> {
  const account = user(key);
  await page.goto("/connexion");
  await page.getByLabel(fr.auth.login.identifier).fill(account.email);
  await page.getByLabel(fr.auth.login.password, { exact: true }).fill(account.password);
  await page.getByLabel(fr.auth.login.password, { exact: true }).press("Enter");
}

export async function signIn(page: Page, key: string): Promise<void> {
  const account = user(key);
  await page.goto("/connexion");
  await fillCredentials(page, account.email, account.password);
}

export async function expectHome(page: Page): Promise<void> {
  // Exact : le nom d'un compte peut contenir « accueil » (le titre de la carte d'accueil est « Bienvenue, <nom> »).
  await expect(page.getByRole("heading", { name: fr.shell.home.title, exact: true, level: 1 })).toBeVisible();
}

/** Ouvre le menu du profil de la barre supérieure (Entrée au clavier, comme un utilisateur sans souris). */
export async function openProfileMenu(page: Page): Promise<void> {
  await page.getByRole("button", { name: /^Profile? ?: / }).click();
  await expect(page.getByRole("menu")).toBeVisible();
}

export async function signOutViaMenu(page: Page): Promise<void> {
  await openProfileMenu(page);
  await page.getByRole("menuitem", { name: fr.shell.profile.signOut }).click();
}

/** L'entreprise courante, qu'elle soit un menu (plusieurs entreprises) ou un simple libellé (une seule). */
export async function expectCompany(page: Page, name: string): Promise<void> {
  await expect(page.getByLabel(`Entreprise : ${name}`)).toBeVisible();
}

export async function switchCompany(page: Page, name: string): Promise<void> {
  await page.getByRole("button", { name: /^Entreprise : / }).click();
  await page.getByRole("menuitemradio", { name: new RegExp(name) }).click();
}

/** Laisse passer l'écart minimal entre deux relectures de session (5 s) avant de simuler le retour d'onglet. */
export const REVALIDATION_WAIT_MS = 5_500;

export async function returnToTab(page: Page): Promise<void> {
  await page.waitForTimeout(REVALIDATION_WAIT_MS);
  await page.evaluate(() => {
    window.dispatchEvent(new Event("focus"));
  });
}
