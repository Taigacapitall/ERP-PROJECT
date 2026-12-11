import { createInstance } from "i18next";
import { initReactI18next } from "react-i18next";

import { en } from "./locales/en";
import { fr } from "./locales/fr";

export const LANGUAGES = ["fr", "en"] as const;
export type Language = (typeof LANGUAGES)[number];
export const DEFAULT_LANGUAGE: Language = "fr";

const STORAGE_KEY = "vorpal.lang";

export function isLanguage(value: unknown): value is Language {
  return LANGUAGES.some((language) => language === value);
}

/** Préférence enregistrée, sinon français. Le stockage peut être indisponible (mode privé). */
function storedLanguage(): Language {
  try {
    const value = window.localStorage.getItem(STORAGE_KEY);
    return isLanguage(value) ? value : DEFAULT_LANGUAGE;
  } catch {
    return DEFAULT_LANGUAGE;
  }
}

function applyToDocument(language: string, title: string): void {
  document.documentElement.lang = language;
  document.title = title;
}

export function createI18n(language: Language = storedLanguage()) {
  const instance = createInstance();
  instance.on("languageChanged", (next) => {
    applyToDocument(next, instance.t("app.title"));
    try {
      window.localStorage.setItem(STORAGE_KEY, next);
    } catch {
      // préférence non mémorisée : sans conséquence
    }
  });
  // Ressources embarquées : `initAsync: false` rend l'initialisation immédiate.
  void instance.use(initReactI18next).init({
    resources: { fr: { translation: fr }, en: { translation: en } },
    lng: language,
    fallbackLng: DEFAULT_LANGUAGE,
    supportedLngs: [...LANGUAGES],
    interpolation: { escapeValue: false }, // React échappe déjà
    initAsync: false,
  });
  applyToDocument(language, instance.t("app.title"));
  return instance;
}
