// Champs texte d'une saisie, à plat (« lines.0.quantity »). Les identifiants ne se corrigent pas à la main.
export function fields(value: unknown, path = ""): [string, string][] {
  if (typeof value === "string") return /(^|\.)(id|\w+_id)$/.test(path) ? [] : [[path, value]];
  if (typeof value !== "object" || value === null) return [];
  return Object.entries(value).flatMap(([key, child]) => fields(child, path === "" ? key : `${path}.${key}`));
}

export function withField(value: unknown, [head, ...rest]: string[], text: string): unknown {
  if (head === undefined) return text;
  const copy = (Array.isArray(value) ? [...(value as unknown[])] : { ...(value as object) }) as Record<string, unknown>;
  copy[head] = withField(copy[head], rest, text);
  return copy;
}

const CODES = ["validation_error", "conflict", "not_found", "forbidden", "dependency_removed", "approval_required", "self_approval_forbidden", "maintenance"] as const;
export const codeKey = (code: string) => `queue.codes.${CODES.find((known) => known === code) ?? "other"}` as const;
