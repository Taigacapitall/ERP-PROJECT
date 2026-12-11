/** Jeton CSRF gardé en mémoire seulement : jamais dans le stockage du navigateur. */
export interface CsrfStore {
  get(): string | null;
  set(token: string | null): void;
}

export function createCsrfStore(): CsrfStore {
  let current: string | null = null;
  return {
    get: () => current,
    set: (token) => {
      current = token;
    },
  };
}
