import { useEffect, useState } from "react";
import { ChevronRight } from "lucide-react";
import {
  defaults,
  type Schema,
  type Module,
  type Action,
  type Property,
} from "./graph";
import { type Profile, type Asset } from "./types";
import { api, upload } from "./api";
import { useLocale } from "./i18n";
import { visibleSchema, numericFieldInvalid } from "./module-configuration";
import { useAssetOptions, type AssetOptions } from "./asset-options";
import { HotkeyRecorder } from "./hotkey-recorder";
import { VolumeControl } from "./volume-control";
const parameterLabels: Record<string, string> = {
  volume: "parameterVolume",
  target_lufs: "parameterTargetLufs",
  gain: "parameterOutputGain",
  silence_floor_dbfs: "parameterInferenceSilence",
  azure_voice: "parameterAzureVoice",
  language: "language",
  smoothing_ms: "volumeSmoothing",
  limiter_enabled: "volumeLimiterEnabled",
  lookahead_ms: "volumeLookahead",
  peak_ceiling_dbfs: "volumePeakCeiling",
  limiter_attack_ms: "volumeLimiterAttack",
  limiter_release_ms: "volumeLimiterRelease",
  azure_language: "asrApiAzureLanguage",
  bailian_api_key: "asrApiBailianKey",
  bailian_region: "asrApiBailianRegion",
  bailian_model: "asrApiBailianModel",
  bailian_base_url: "asrApiBailianBaseUrl",
  bailian_enable_itn: "asrApiBailianITN",
  max_segment_seconds: "asrApiMaxSegment",
  silence_ms: "asrApiSilence",
  minimum_speech_ms: "asrApiMinimumSpeech",
  silence_dbfs: "asrApiSilenceLevel",
  mode: "parameterMode",
  mix: "parameterDenoiseMix",
  source_language: "translationSourceLanguage",
  target_language: "translationTargetLanguage",
  final_only: "translationFinalOnly",
  skip_same_language: "translationSkipSameLanguage",
  api_key: "translationApiKey",
  base_url: "translationBaseUrl",
  model: "translationModel",
  engine_key: "translationEngineKey",
  engine_secret: "translationEngineSecret",
  engine_app_id: "translationEngineAppId",
  baidu_interface: "translationBaiduInterface",
  deepl_plan: "translationDeeplPlan",
  tencent_region: "translationTencentRegion",
  overlay_enabled: "overlayEnabled",
  overlay_opacity: "overlayOpacity",
  overlay_width: "overlayWidth",
  overlay_height: "overlayHeight",
  overlay_x: "overlayX",
  overlay_y: "overlayY",
  overlay_font_size: "overlayFontSize",
  overlay_language: "overlayLanguage",
  overlay_hotkey: "overlayHotkey",
  overlay_hide_after_send: "overlayHideAfterSend",
  overlay_start_hidden: "overlayStartHidden",
  overlay_click_through: "overlayClickThrough",
  overlay_max_sentences: "overlayMaxSentences",
  overlay_display_seconds: "overlayDisplaySeconds",

  delay_ms: "parameterDelay",
  control_timeout_ms: "parameterControlTimeout",
  onset_protection_ms: "parameterOnsetProtection",
  open_threshold: "parameterOpenThreshold",
  close_threshold: "parameterCloseThreshold",
  open_hold_ms: "parameterOpenHold",
  close_hold_ms: "parameterCloseHold",
  min_open_ms: "parameterMinOpen",
  min_close_ms: "parameterMinClose",
  ema_open_alpha: "parameterEmaOpen",
  ema_close_alpha: "parameterEmaClose",
  fast_open_score: "parameterFastScore",
  fast_open_energy_db: "parameterFastEnergy",
  veto_score: "parameterVeto",
  silence_close_energy_db: "parameterSilenceEnergy",
  silence_close_ms: "parameterSilenceDuration",
  attack_ms: "parameterFadeIn",
  release_ms: "parameterFadeOut",
  azure_rate: "parameterAzureRate",
  azure_pitch: "parameterAzurePitch",
  qwen_model: "ttsQwenModel",
  qwen_voice: "ttsQwenVoice",
  qwen_workspace_id: "ttsQwenWorkspace",
};
const parameterHints: Record<string, string> = {
  volume: "volumeMappingHint",
  smoothing_ms: "volumeSmoothingHint",
  limiter_enabled: "volumeLimiterHint",
  base_url: "translationBaseHint",
  mix: "parameterDenoiseMixHint",
  source_language: "translationSourceHint",
  final_only: "translationFinalHint",
  skip_same_language: "translationSkipSameLanguageHint",
  overlay_hotkey: "overlayHotkeyHint",
  overlay_x: "overlayXHint",
  overlay_y: "overlayYHint",
  overlay_click_through: "overlayClickThroughHint",
  overlay_display_seconds: "overlayDisplaySecondsHint",
  overlay_hide_after_send: "overlayHideAfterSendHint",

  delay_ms: "parameterDelayHint",
  control_timeout_ms: "parameterControlTimeoutHint",
  onset_protection_ms: "parameterOnsetProtectionHint",
  open_threshold: "parameterOpenThresholdHint",
  close_threshold: "parameterCloseThresholdHint",
  fast_open_score: "parameterFastScoreHint",
  veto_score: "parameterVetoHint",
  azure_rate: "parameterAzureRateHint",
  azure_pitch: "parameterAzurePitchHint",
  qwen_model: "ttsQwenModelHint",
  qwen_voice: "ttsQwenVoiceHint",
  qwen_workspace_id: "ttsQwenWorkspaceHint",
};

export function parameterLabel(
  key: string,
  property: Property,
  t: ReturnType<typeof useLocale>["t"],
) {
  return (
    property.title ||
    (parameterLabels[key] && t(parameterLabels[key])) ||
    (property.format === "profile_id" ? t("selectVoice") : key)
  );
}

function JsonParameterInput({
  value,
  type,
  change,
}: {
  value: unknown;
  type: "array" | "object";
  change: (value: unknown) => void;
}) {
  const { t } = useLocale();
  const serialized = typeof value === "string" ? value : JSON.stringify(value);
  const [text, setText] = useState(serialized ?? "");
  useEffect(() => {
    setText((previous) => {
      try {
        if (JSON.stringify(JSON.parse(previous)) === serialized)
          return previous;
      } catch {
        // Preserve invalid input while the parent still holds the same draft.
      }
      return serialized ?? "";
    });
  }, [serialized]);
  const invalid = typeof value === "string";
  return (
    <>
      <textarea
        value={text}
        rows={3}
        aria-invalid={invalid || undefined}
        onChange={(event) => {
          const draft = event.target.value;
          setText(draft);
          try {
            const parsed = JSON.parse(draft);
            const valid =
              type === "array"
                ? Array.isArray(parsed)
                : parsed !== null &&
                  typeof parsed === "object" &&
                  !Array.isArray(parsed);
            change(valid ? parsed : draft);
          } catch {
            change(draft);
          }
        }}
      />
      {invalid && (
        <small role="alert" className="error">
          {t("workbenchInvalidJson")}
        </small>
      )}
    </>
  );
}

export function Fields({
  schema,
  values,
  set,
  profiles,
  assets,
  assetOptions = { fields: {} },
  disabled = false,
  compact = false,
  showPolicy = true,
}: {
  schema: Schema;
  values: Record<string, unknown>;
  set: (v: Record<string, unknown>) => void;
  profiles: Profile[];
  assets: Asset[];
  assetOptions?: AssetOptions;
  disabled?: boolean;
  compact?: boolean;
  showPolicy?: boolean;
}) {
  const { t, language } = useLocale();
  return (
    <fieldset className="fields" disabled={disabled}>
      {Object.entries(visibleSchema(schema, values).properties).map(
        ([key, p]) => {
          const value = key in values ? values[key] : (p.default ?? "");
          const hint = parameterHints[key]
            ? t(parameterHints[key])
            : p.description;
          const enumLabel = (option: unknown) => {
            const label = p.enum_labels?.[String(option)];
            return typeof label === "string"
              ? label
              : label?.[language] || label?.en || String(option);
          };
          const change = (v: unknown) => set({ ...values, [key]: v });
          const isAsset = p.format === "asset_id";
          const choices = assetOptions.fields[key] || [];
          const options =
            (isAsset ? choices.map((v) => v.sha256) : p.enum) ||
            (p.format === "profile_id"
              ? profiles.map((v) => v.profile_id)
              : null);
          const selectedIndex =
            options?.findIndex((option) => Object.is(option, value)) ?? -1;
          const invalidAsset =
            isAsset &&
            !!value &&
            !assetOptions.loading &&
            !assetOptions.failed &&
            selectedIndex < 0;
          return (
            <label key={key} title={compact ? hint : undefined}>
              <span>
                {parameterLabel(key, p, t)}
                {schema.required?.includes(key) && " *"}
                <small>
                  {[
                    p.unit,
                    showPolicy && p.apply_policy === "hot"
                      ? t("hot")
                      : showPolicy && p.apply_policy === "reprepare"
                        ? t("reprepare")
                        : "",
                  ]
                    .filter(Boolean)
                    .join(" · ")}
                </small>
              </span>
              {p.format === "perceived_volume" ? (
                <VolumeControl
                  value={value}
                  maximum={p.maximum}
                  change={change}
                />
              ) : key === "overlay_hotkey" ? (
                <HotkeyRecorder value={String(value)} change={change} />
              ) : p.type === "boolean" ? (
                <input
                  type="checkbox"
                  checked={Boolean(value)}
                  onChange={(e) => change(e.target.checked)}
                />
              ) : options ? (
                <select
                  value={
                    selectedIndex < 0 ? "" : String(options[selectedIndex])
                  }
                  required={schema.required?.includes(key)}
                  disabled={
                    isAsset && (assetOptions.loading || assetOptions.failed)
                  }
                  onChange={(e) => {
                    const index = options.findIndex(
                      (value) => String(value) === e.target.value,
                    );
                    const option = index < 0 ? "" : options[index];
                    const selected = choices.find((c) => c.sha256 === option);
                    set({
                      ...values,
                      [key]: option,
                      ...(isAsset && selected?.profile_id
                        ? { profile_id: selected.profile_id }
                        : {}),
                      ...(isAsset &&
                      selected?.profile_id &&
                      "model_path" in values
                        ? { model_path: "" }
                        : {}),
                    });
                  }}
                >
                  <option value="">
                    {isAsset && !schema.required?.includes(key)
                      ? t("automaticAsset")
                      : t("select")}
                  </option>
                  {options.map((o, index) => (
                    <option key={String(o) + index} value={String(o)}>
                      {isAsset
                        ? choices.find((v) => v.sha256 === o)?.profile_id
                          ? t("initializedAsset", {
                              name: choices.find((v) => v.sha256 === o)
                                ?.profile_name,
                            })
                          : choices.find((v) => v.sha256 === o)?.source_model_id
                        : profiles.find((v) => v.profile_id === o)?.name ||
                          enumLabel(o)}
                    </option>
                  ))}
                </select>
              ) : p.type === "array" || p.type === "object" ? (
                <JsonParameterInput
                  value={value}
                  type={p.type}
                  change={change}
                />
              ) : p.type === "null" ? (
                <output>null</output>
              ) : (
                <input
                  type={
                    p.secret
                      ? "password"
                      : p.type === "number" || p.type === "integer"
                        ? "number"
                        : "text"
                  }
                  min={p.minimum}
                  max={p.maximum}
                  aria-invalid={numericFieldInvalid(p, value) || undefined}
                  step={
                    p.ui_step ??
                    p.multipleOf ??
                    (p.type === "integer" ? 1 : "any")
                  }
                  value={String(value ?? "")}
                  required={schema.required?.includes(key)}
                  onChange={(e) =>
                    change(
                      p.type === "number" || p.type === "integer"
                        ? e.target.value === ""
                          ? ""
                          : Number(e.target.value)
                        : e.target.value,
                    )
                  }
                />
              )}
              {numericFieldInvalid(p, value) && (
                <small role="alert" className="error">
                  {t("parameterNumericRange", {
                    min: p.minimum ?? "−∞",
                    max: p.maximum ?? "∞",
                  })}
                </small>
              )}
              {isAsset && (
                <>
                  {assetOptions.loading && (
                    <small>{t("loadingAssetOptions")}</small>
                  )}
                  {assetOptions.failed && (
                    <small role="alert">{t("assetOptionsFailed")}</small>
                  )}
                  {!assetOptions.loading &&
                    !assetOptions.failed &&
                    !choices.length && <small>{t("noUsableAssets")}</small>}
                  {invalidAsset && (
                    <small role="alert">
                      {t("unavailableAsset")}{" "}
                      <button
                        type="button"
                        className="text"
                        onClick={() => change("")}
                      >
                        {t("clearAsset")}
                      </button>
                    </small>
                  )}
                </>
              )}
              {!compact && hint && <small>{hint}</small>}
            </label>
          );
        },
      )}
    </fieldset>
  );
}
export function ActionForm({
  module,
  action,
  profiles,
  assets,
  run,
  profileId,
  boundProfile = false,
  disabled = false,
}: {
  module: Module;
  action: Action;
  profiles: Profile[];
  assets: Asset[];
  run: (path: string, payload: any) => Promise<any>;
  profileId?: string | null;
  boundProfile?: boolean;
  disabled?: boolean;
}) {
  const { t } = useLocale();
  const label = ["enroll", "bake", "validate_artifact"].includes(action.id)
    ? t(action.id === "validate_artifact" ? "validateArtifact" : action.id)
    : action.label;
  const [args, setArgs] = useState<Record<string, unknown>>({
    ...defaults(action.settings_schema),
    ...(profileId && action.settings_schema.properties?.profile_id
      ? { profile_id: profileId }
      : {}),
  });
  const [file, setFile] = useState<File | null>(null);
  const assetOptions = useAssetOptions(
    module,
    String(args.profile_id || profileId || ""),
    action.id,
  );
  const [busy, setBusy] = useState(false);
  const schema = {
    ...action.settings_schema,
    properties: Object.fromEntries(
      Object.entries(action.settings_schema.properties || {}).filter(
        ([, p]) =>
          p.format !== "upload_id" &&
          !(boundProfile && p.format === "profile_id"),
      ),
    ),
  };
  return (
    <form
      className="action-form"
      onSubmit={async (e) => {
        e.preventDefault();
        setBusy(true);
        let id;
        try {
          id = file ? (await upload(file)).file_id : undefined;
          await run(
            `modules/${module.manifest.module_id}/actions/${action.id}`,
            {
              ...args,
              ...(boundProfile ? { profile_id: profileId } : {}),
              ...(id ? { file_id: id } : {}),
            },
          );
        } catch (error) {
          if (id) await api("uploads/" + id, "DELETE");
          window.dispatchEvent(
            new CustomEvent("obmic-error", { detail: String(error) }),
          );
        } finally {
          setBusy(false);
        }
      }}
    >
      <h4>{label}</h4>
      {action.id === "validate_artifact" && (
        <p className="muted">{t("validateArchiveHint")}</p>
      )}
      <Fields
        schema={schema}
        values={args}
        set={setArgs}
        profiles={profiles}
        assets={assets}
        assetOptions={assetOptions}
        disabled={busy || disabled}
      />
      {Object.values(action.settings_schema.properties || {}).some(
        (p) => p.format === "upload_id",
      ) && (
        <label className="file-label">
          {t("enrollmentAudio")}
          <input
            type="file"
            accept=".wav,.flac"
            required
            onChange={(e) => setFile(e.target.files?.[0] || null)}
          />
        </label>
      )}
      <button
        disabled={busy || disabled || (boundProfile && !profileId)}
        className="secondary"
      >
        {busy ? t("submitting") : label}
        <ChevronRight size={14} />
      </button>
    </form>
  );
}
