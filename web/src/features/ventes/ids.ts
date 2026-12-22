/** UUID v4 canonique. `randomUUID` n'existe qu'en contexte sûr : repli sur `getRandomValues` (HTTP en réseau local). */
export function newId(): string {
  if (typeof globalThis.crypto.randomUUID === "function") {
    return globalThis.crypto.randomUUID();
  }
  const bytes = globalThis.crypto.getRandomValues(new Uint8Array(16));
  const hex = Array.from(bytes, (byte, index) => {
    const value = index === 6 ? (byte & 0x0f) | 0x40 : index === 8 ? (byte & 0x3f) | 0x80 : byte;
    return value.toString(16).padStart(2, "0");
  }).join("");
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
}

/** À générer une fois par intention, puis à réutiliser pour chaque nouvel essai (C-8). */
export function newIdempotencyKey(): string {
  return newId();
}
