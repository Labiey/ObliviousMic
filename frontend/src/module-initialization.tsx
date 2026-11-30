import { useState, useEffect } from "react";
import { defaults, type Module } from "./graph";
import { api, upload } from "./api";
import { useLocale } from "./i18n";
import { Fields } from "./forms";
import { useAssetOptions } from "./asset-options";

export function ModuleInitialization({
  module,
  settings,
  profileId,
  run,
}: {
  module: Module;
  settings?: Record<string, unknown>;
  profileId: string;
  run: (path: string, payload: any) => Promise<any>;
}) {
  const { t } = useLocale();
  const [file, setFile] = useState<File | null>(null),
    [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  const [fileOwner, setFileOwner] = useState("");
  const [state, setState] = useState(module.readiness);
  const action = module.actions.find(
    (a) => a.id === module.setup?.initialize_action,
  );
  const [args, setArgs] = useState<Record<string, unknown>>(
    defaults(action?.settings_schema || {}),
  );
  const assetOptions = useAssetOptions(module, profileId, action?.id);
  const settingsKey = JSON.stringify(settings || {});
  useEffect(() => {
    let cancelled = false;
    const timer = window.setTimeout(
      () =>
        api(`modules/${module.manifest.module_id}/setup/check`, "POST", {
          profile_id: profileId,
          settings: JSON.parse(settingsKey),
        })
          .then((value) => {
            if (!cancelled) {
              setState(value);
              setError("");
            }
          })
          .catch((e) => {
            if (!cancelled) setError(String(e));
          }),
      150,
    );
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [module.readiness, module.manifest.module_id, profileId, settingsKey]);
  const automatic = state?.resources.some(
    (r) => r.auto_download && !r.asset_id,
  );
  const missingLocal =
    state?.resources.filter((r) => r.local_import && !r.asset_id) || [];
  async function submit(operation: () => Promise<any>) {
    setBusy(true);
    setError("");
    try {
      await operation();
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="panel form-panel module-initialization">
      <h3>{t("moduleInitialization")}</h3>
      <p>{t("minimalSetupHint")}</p>
      <span className="pill">
        {t("setup_" + (state?.state || "initialization_required"))}
      </span>
      <div className="setup-resources">
        {state?.resources.map((r) => (
          <div className="setup-resource" key={r.id}>
            <strong>
              {r.id === "speaker"
                ? t("speakerModel")
                : r.id === "template"
                  ? t("separatorTemplate")
                  : r.id}
            </strong>
            <span>{r.license}</span>
            <span className="pill">
              {t(
                r.asset_id
                  ? "resourceReady"
                  : r.auto_download
                    ? "resourceDownload"
                    : "resourceLocal",
              )}
            </span>
          </div>
        ))}
      </div>
      {automatic && (
        <button
          className="secondary"
          disabled={busy}
          onClick={() =>
            submit(() =>
              run(`modules/${module.manifest.module_id}/setup/prepare`, {}),
            )
          }
        >
          {t("prepareResources")}
        </button>
      )}
      {missingLocal.map((r) => (
        <label className="file-label" key={r.id}>
          {t("authorizedTemplate")}
          <small>{t("templateLicenseHint")}</small>
          <input
            type="file"
            accept=".onnx"
            aria-label={t("authorizedTemplate")}
            disabled={busy}
            onChange={(e) => {
              const selected = e.target.files?.[0];
              if (selected)
                submit(async () => {
                  const uploaded = await upload(selected, "model");
                  try {
                    return await run(
                      `modules/${module.manifest.module_id}/setup/import`,
                      {
                        role: r.id,
                        file_id: uploaded.file_id,
                        authorized: true,
                      },
                    );
                  } catch (err) {
                    await api("uploads/" + uploaded.file_id, "DELETE");
                    throw err;
                  }
                });
            }}
          />
        </label>
      ))}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          if (file && fileOwner === profileId)
            submit(async () => {
              const uploaded = await upload(file);
              try {
                return await run(
                  `modules/${module.manifest.module_id}/actions/${module.setup!.initialize_action}`,
                  { ...args, file_id: uploaded.file_id, profile_id: profileId },
                );
              } catch (err) {
                await api("uploads/" + uploaded.file_id, "DELETE");
                throw err;
              }
            });
        }}
      >
        {action && module.setup?.initialization_fields?.length ? (
          <Fields
            schema={{
              ...action.settings_schema,
              properties: Object.fromEntries(
                Object.entries(action.settings_schema.properties || {}).filter(
                  ([key]) => module.setup!.initialization_fields!.includes(key),
                ),
              ),
            }}
            values={args}
            set={setArgs}
            profiles={[]}
            assets={[]}
            assetOptions={assetOptions}
          />
        ) : null}
        <label className="file-label">
          {t("initializationAudio", {
            seconds: module.setup?.minimum_audio_seconds || 3,
          })}
          <input
            key={profileId}
            required
            type="file"
            accept=".wav,.flac"
            aria-label={t("enrollmentAudio")}
            onChange={(e) => {
              setFile(e.target.files?.[0] || null);
              setFileOwner(profileId);
            }}
          />
        </label>
        <button
          disabled={
            busy ||
            !profileId ||
            automatic ||
            missingLocal.length > 0 ||
            !file ||
            fileOwner !== profileId
          }
        >
          {busy
            ? t("submitting")
            : t(state?.state === "ready" ? "reinitialize" : "initialize")}
        </button>
      </form>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
    </section>
  );
}
