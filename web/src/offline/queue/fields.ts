// Champs d'une saisie, à plat (« lines.0.quantity »), leurs libellés et les messages de refus.
import type { QueueOwner } from "@vorpal/offline-core";
import type { TFunction } from "i18next";

import { isKnownErrorCode } from "@/i18n/apiErrors";
import { frQueue } from "@/i18n/locales/ventes.queue.fr";

const NAMES = [
  "name", "nif", "rccm", "address", "email", "phone", "role", "payment_terms_days", "payment_terms_label", "preferred_currency",
  "due_date", "invoice_date", "currency", "amount", "method", "payment_date", "reference", "designation", "item_code", "quantity",
  "unit_price_ht", "discount_percent", "tax_group",
] as const;
const GROUPS = ["contacts", "lines", "allocations"] as const;

/** Les identifiants ne se corrigent pas à la main. */
export function fields(value: unknown, path = ""): [string, string][] {
  if (typeof value === "string" || typeof value === "number") return /(^|\.)(id|\w+_id)$/.test(path) ? [] : [[path, String(value)]];
  if (typeof value !== "object" || value === null) return [];
  return Object.entries(value).flatMap(([key, child]) => fields(child, path === "" ? key : `${path}.${key}`));
}

/** Un nombre reste un nombre ; une saisie illisible part telle quelle et c'est le serveur qui la refuse. */
export function withField(value: unknown, [head, ...rest]: string[], text: string): unknown {
  if (head === undefined) return typeof value === "number" && /^\d+$/.test(text) ? Number(text) : text;
  const copy = (Array.isArray(value) ? [...(value as unknown[])] : { ...(value as object) }) as Record<string, unknown>;
  copy[head] = withField(copy[head], rest, text);
  return copy;
}

export function fieldLabel(path: string, t: TFunction): string {
  const parts = path.split(".");
  const last = parts.at(-1) ?? path;
  const name = NAMES.find((known) => known === last);
  const label = name === undefined ? t("queue.fields.other", { name: last }) : t(`queue.fields.${name}`);
  const group = GROUPS.find((known) => known === parts[0]);
  return group === undefined ? label : `${t(`queue.fields.${group}`, { n: Number(parts[1]) + 1 })} · ${label}`;
}

export function codeMessage(code: string, t: TFunction): string {
  if (Object.hasOwn(frQueue.codes, code) && code !== "other") return t(`queue.codes.${code as keyof typeof frQueue.codes}`, { code });
  if (isKnownErrorCode(code)) return t(`errors.codes.${code}`);
  return t("queue.codes.other", { code });
}

/** Cloisonnement : une personne ne voit que ses opérations, dans l'entreprise ouverte. */
export function ownedBy(owner: QueueOwner | null) {
  return (item: { readonly owner: QueueOwner }): boolean =>
    owner !== null && item.owner.userId === owner.userId && item.owner.companyId === owner.companyId;
}
