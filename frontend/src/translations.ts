import zh from "./locales/zh-CN";
import en from "./locales/en";
import ja from "./locales/ja";
export const languageCatalogs: Record<
  string,
  { name: string; messages: Record<string, string> }
> = {
  "zh-CN": { name: "简体中文", messages: zh },
  en: { name: "English", messages: en },
  ja: { name: "日本語", messages: ja },
};
export function translate(
  language: string,
  key: string,
  variables: Record<string, unknown> = {},
): string {
  const value =
    languageCatalogs[language]?.messages[key] ||
    zh[key as keyof typeof zh] ||
    key;
  return value.replace(/\{(\w+)\}/g, (whole, name) =>
    variables[name] === undefined ? whole : String(variables[name]),
  );
}
