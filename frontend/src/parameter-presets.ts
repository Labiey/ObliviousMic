export type ParameterPreset = {
  table_schema?: number;
  preset_id: string;
  module_id: string;
  module_version: string;
  name: string;
  revision: number;
  compatible?: boolean;
  settings?: Record<string, unknown>;
  secret_fields?: string[];
};
export type PresetBinding = {
  id?: string;
  record?: ParameterPreset;
  dirty?: boolean;
  link: (preset: ParameterPreset | null) => void;
  remember: (preset: ParameterPreset, ownRename?: boolean) => void;
  track?: (operation: Promise<unknown>) => void;
};

export function editedPreset(
  record: ParameterPreset,
  settings: Record<string, unknown>,
  version = record.module_version,
): ParameterPreset {
  return {
    ...record,
    module_version: version,
    settings: structuredClone(settings),
  };
}

export function presetValues(preset: ParameterPreset) {
  if (!preset.compatible || !preset.settings)
    throw new Error("preset_settings_incompatible");
  return structuredClone(preset.settings);
}

export function presetErrorKey(error: unknown) {
  const value = String(error);
  if (value.includes("preset_name_exists")) return "presetNameExists";
  if (value.includes("preset_revision_conflict")) return "presetConflict";
  if (value.includes("preset_settings_incompatible"))
    return "presetIncompatible";
  if (value.includes("preset_upgrade_incompatible"))
    return "nodeUpgradeIncompatible";
  if (value.includes("preset_voice_unavailable"))
    return "presetVoiceUnavailable";
  if (value.includes("preset_link_unavailable")) return "presetLinkUnavailable";
  if (value.includes("preset_link_incompatible"))
    return "presetLinkIncompatible";
  if (value.includes("live_preset_requires_reprepare"))
    return "livePresetRequiresReprepare";
  if (value.includes("preset_in_use")) return "presetInUse";
  if (value.includes("preset_last_table")) return "lastParameterTable";
  return null;
}
