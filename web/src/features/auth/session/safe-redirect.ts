import { PATHS } from "./state";

// Caractères de contrôle (dont tabulation et retour à la ligne, que les navigateurs retirent d'une URL).
// eslint-disable-next-line no-control-regex
const CONTROL = /[\u0000-\u001f\u007f-\u009f]/;
const FALLBACK = PATHS.home;

/**
 * Chemin à retrouver après la connexion. N'est accepté qu'un chemin interne : il commence par UN seul « / »,
 * sans « // », « /\ », schéma, hôte, caractère de contrôle ni échappement qui en fabriquerait un. Sinon : l'accueil.
 */
export function safeRedirect(candidate: string | null | undefined): string {
  if (candidate === null || candidate === undefined || candidate === "") {
    return FALLBACK;
  }
  if (CONTROL.test(candidate) || !candidate.startsWith("/")) {
    return FALLBACK;
  }
  if (candidate.startsWith("//") || candidate.includes("\\")) {
    return FALLBACK;
  }
  // Un « %2f », « %5c » ou « %0a » décodé par un intermédiaire redonnerait un des cas refusés ci-dessus.
  if (/%(?:2f|5c|0[0-9a-f]|1[0-9a-f]|7f)/i.test(candidate)) {
    return FALLBACK;
  }
  try {
    const parsed = new URL(candidate, "http://interne.invalide");
    if (parsed.origin !== "http://interne.invalide") {
      return FALLBACK;
    }
  } catch {
    return FALLBACK;
  }
  return candidate;
}

const STEP_PAGES = new Set<string>([PATHS.home, PATHS.login, PATHS.password, PATHS.company]);

/** Adresse de l'écran de connexion qui retient la page demandée (sauf accueil et écrans d'étape). */
export function loginLocation(requested: string): string {
  const target = safeRedirect(requested);
  const path = target.split(/[?#]/, 1)[0] ?? target;
  return STEP_PAGES.has(path) ? PATHS.login : `${PATHS.login}?suite=${encodeURIComponent(target)}`;
}

/** Où envoyer une session ouverte : l'étape imposée par le serveur, sinon la page retenue. */
export function destinationAfterSignIn(
  gate: { readonly to: string } | null,
  suite: string | null,
): string {
  const requested = safeRedirect(suite);
  if (gate === null) {
    return requested;
  }
  return requested === PATHS.home || gate.to === PATHS.password
    ? gate.to
    : `${gate.to}?suite=${encodeURIComponent(requested)}`;
}
