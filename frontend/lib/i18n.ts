import enDict from "../i18n/en.json";
import hiDict from "../i18n/hi.json";

export type SupportedLang = "en" | "hi";
export type I18nDict = typeof enDict;

const DICTS: Record<SupportedLang, I18nDict> = {
  en: enDict,
  hi: hiDict,
};

export function getDict(lang: string | undefined): I18nDict {
  return lang === "hi" ? DICTS.hi : DICTS.en;
}

export function formatMessage(template: string, vars: Record<string, string>): string {
  return Object.entries(vars).reduce(
    (acc, [k, v]) => acc.replaceAll(`{${k}}`, v),
    template
  );
}

/**
 * Translates an English status label returned by the backend into Hindi when `hi` is selected,
 * without placing raw enum identifiers in the rendered UI.
 */
export function translateStatusLabel(englishLabel: string, lang: SupportedLang): string {
  if (lang === "en") return englishLabel;
  const entries = Object.entries(enDict.status_labels) as Array<[keyof I18nDict["status_labels"], string]>;
  const matched = entries.find(([, label]) => label.toLowerCase() === englishLabel.toLowerCase());
  if (!matched) return englishLabel;
  return hiDict.status_labels[matched[0]] || englishLabel;
}
