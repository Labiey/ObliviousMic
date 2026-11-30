import { languageCatalogs } from "./translations";
import type { Module } from "./graph";

export type CatalogEntry = {
  module_id: string;
  name: string;
  version: string;
  license: string;
  license_url: string;
  description: string;
  sha256: string;
  bytes: number;
  compatible: boolean;
  weight_status: string;
  display_names?: Record<string, string>;
  descriptions?: Record<string, string>;
};

const names: Record<string, string> = {
  "core.delay": "delayModuleName",
  "core.gate": "gateModuleName",
  "core.merge": "mergeModuleName",
  "org.obliviousmic.loudness": "loudnessModuleName",
  "org.obliviousmic.campplus": "catalogCampplusName",
  "org.obliviousmic.bsrnn": "catalogBsrnnName",
  "org.obliviousmic.asr": "catalogWhisperName",
  "org.obliviousmic.broadcast": "catalogBroadcastName",
  "org.obliviousmic.denoise": "catalogDenoiseName",
  "org.obliviousmic.tts": "catalogTtsName",
  "org.obliviousmic.subtitles": "catalogSubtitlesName",
  "org.obliviousmic.translate": "translationModuleName",
  "org.obliviousmic.asr_api": "catalogAsrApiName",
  "core.volume": "volumeModuleName",
};
const descriptions: Record<string, string> = {
  campplus: "campplusDescription",
  bsrnn: "bsrnnDescription",
  asr: "asrDescription",
  broadcast: "broadcastDescription",
  denoise: "denoiseDescription",
  tts: "ttsDescription",
  subtitles: "subtitlesDescription",
  translate: "translateDescription",
  asr_api: "asrApiDescription",
};

function localized(
  values: Record<string, string> | undefined,
  key: string | undefined,
  language: string,
  fallback: string,
): string {
  if (values) {
    const requested = values[language],
      english = values.en;
    return (
      (typeof requested === "string" && requested.trim()) ||
      (typeof english === "string" && english.trim()) ||
      fallback
    );
  }
  // Module copy uses an English fallback independently of framework messages.
  return (
    (key && languageCatalogs[language]?.messages[key]) ||
    (key && languageCatalogs.en.messages[key]) ||
    fallback
  );
}

export function catalogName(entry: CatalogEntry, language: string): string {
  return moduleName(entry.module_id, language, entry.display_names, entry.name);
}

export function moduleLabel(module: Module, language: string): string {
  return moduleName(
    module.manifest.module_id,
    language,
    module.manifest.display_names,
    module.manifest.name ||
      (names[module.manifest.module_id] ? undefined : "unknow"),
  );
}

// Every module surface uses the same ID-based names, independent of its package
// version or the legacy name stored in an installed manifest.
export function moduleName(
  moduleId: string,
  language: string,
  displayNames?: Record<string, string>,
  fallback = moduleId
    .replace(/^org\.obliviousmic\./, "")
    .replace(/^core\./, ""),
): string {
  const key = names[moduleId];
  return localized(
    displayNames,
    key,
    language,
    (key && languageCatalogs.en.messages[key]) || fallback,
  );
}

export function catalogDescription(
  entry: CatalogEntry,
  language: string,
): string {
  return localized(
    entry.descriptions,
    descriptions[entry.name],
    language,
    entry.description,
  );
}

export function catalogMatches(
  entry: CatalogEntry,
  language: string,
  query: string,
): boolean {
  const needle = query.trim().toLocaleLowerCase();
  return catalogName(entry, language).toLocaleLowerCase().includes(needle);
}
