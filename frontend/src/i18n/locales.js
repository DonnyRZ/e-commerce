export const LOCALE_LABELS = {
  id: "Bahasa Indonesia",
  en: "English",
};
export const SUPPORTED_LOCALES = Object.keys(LOCALE_LABELS);
export const DEFAULT_LOCALE = "en";
export const EDITOR_LOCALES = [DEFAULT_LOCALE, ...SUPPORTED_LOCALES.filter((locale) => locale !== DEFAULT_LOCALE)];
