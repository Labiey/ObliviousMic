import { useEffect, useState } from "react";
import { api } from "./api";
import { ConfigurationActions } from "./configuration-actions";
import { ActionForm, Fields } from "./forms";
import type { Module, Schema } from "./graph";
import { useLocale } from "./i18n";
import { ModuleInitialization } from "./module-initialization";
import { matchesConditions } from "./module-configuration";
import type { AssetOptions } from "./asset-options";
import type { NodeParameterLayout } from "./node-parameters";
import type { Asset } from "./types";

type Archive = {
  owner_id: string;
  name: string;
  ready: boolean;
  artifacts: Record<string, string>;
};

/** Archive ownership is module-scoped; the current parameter table only stores its reference. */
export function ModelArchives({
  module,
  values,
  schema,
  assets,
  options,
  edit,
  save,
  run,
  disabled,
  enabled,
  layout,
}: {
  module: Module;
  values: Record<string, unknown>;
  schema: Schema;
  assets: Asset[];
  options: AssetOptions;
  edit: (values: Record<string, unknown>) => void;
  save: () => Promise<unknown>;
  run: (path: string, values: any) => Promise<any>;
  disabled: boolean;
  enabled: boolean;
  layout: NodeParameterLayout;
}) {
  const { t } = useLocale();
  const [state, setState] = useState<{ key: string; archives: Archive[] }>({
    key: "",
    archives: [],
  });
  const [error, setError] = useState("");
  const path = `modules/${module.manifest.module_id}/model-archives`;
  const query = `?version=${encodeURIComponent(module.manifest.module_version)}`;
  const requestKey = path + query;
  const loading = state.key !== requestKey;
  const archives = loading ? [] : state.archives;
  function setArchives(change: (current: Archive[]) => Archive[]) {
    setState((current) => ({
      key: requestKey,
      archives: change(current.key === requestKey ? current.archives : []),
    }));
  }
  const profileId = String(values.profile_id || "");
  const selected = archives.find((r) => r.owner_id === profileId);
  const kinds = [
    ...new Set([
      ...(module.setup?.artifacts || []),
      ...(module.setup?.requirements || []).flatMap(
        (rule) => rule.artifacts || [],
      ),
    ]),
  ];
  useEffect(() => {
    if (!enabled) return;
    let cancelled = false;
    // Polling revalidates in the background. Keep the last result and selection
    // usable; only changing module/version starts an empty initial load.
    api(path + query).then(
      (value) => {
        if (!cancelled) {
          setState({ key: requestKey, archives: value.archives });
          setError("");
        }
      },
      (e) => {
        if (!cancelled) {
          setError(String(e));
          setState((current) =>
            current.key === requestKey
              ? current
              : { key: requestKey, archives: [] },
          );
        }
      },
    );
    return () => {
      cancelled = true;
    };
  }, [enabled, requestKey, module.readiness]);
  function select(id: string) {
    edit({
      ...values,
      profile_id: id,
      ...("model_path" in values ? { model_path: "" } : {}),
      ...("embedding_path" in values ? { embedding_path: "" } : {}),
      ...("model_asset" in values ? { model_asset: "" } : {}),
    });
  }
  if (!enabled) return layout(null);
  const editor = (quick: boolean) => (
    <section className="module-archive-panel" aria-label={t("modelArchives")}>
      <h3>{t("modelArchives")}</h3>
      <p className="configuration-context muted">{t("modelArchivesHint")}</p>
      <div className="parameter-table-toolbar">
        <label className="configuration-picker parameter-table-picker">
          <span>{t("selectedModelArchive")}</span>
          <select
            aria-label={t("selectedModelArchive")}
            value={profileId}
            disabled={disabled || loading}
            onChange={(e) => select(e.target.value)}
          >
            {!selected && (
              <option value={profileId}>
                {t(loading ? "loading" : "unavailableModelArchive")}
              </option>
            )}
            {archives.map((r) => (
              <option key={r.owner_id} value={r.owner_id}>
                {r.name} ·{" "}
                {t(r.ready ? "archiveReady" : "archiveNotInitialized")}
              </option>
            ))}
          </select>
        </label>
        <ConfigurationActions
          kind="archive"
          name={selected?.name || ""}
          disabled={disabled || loading}
          deleteBlocked={!selected ? "unavailableModelArchive" : undefined}
          explainError={(e) =>
            String(e).includes("model_archive_in_use")
              ? t("modelArchiveInUse")
              : String(e)
          }
          create={async (name) => {
            const result = await api(path, "POST", { name });
            setArchives((current) => [
              ...current,
              { ...result, ready: false, artifacts: {} },
            ]);
            select(result.owner_id);
          }}
          rename={async (name) => {
            const result = await api(`${path}/${profileId}`, "PATCH", { name });
            setArchives((current) =>
              current.map((r) =>
                r.owner_id === profileId ? { ...r, name: result.name } : r,
              ),
            );
          }}
          remove={async () => {
            const result = await api(`${path}/${profileId}/references`);
            if (result.references.length) {
              const names = result.references
                .filter((r: { name?: string }) => r.name)
                .map((r: { name: string }) => r.name);
              throw new Error(
                t("modelArchiveInUse") +
                  (names.length ? ` (${names.join(", ")})` : ""),
              );
            }
            await api(`${path}/${profileId}`, "DELETE");
            const remaining = archives.filter((r) => r.owner_id !== profileId);
            setArchives((current) =>
              current.filter((r) => r.owner_id !== profileId),
            );
            select(
              (remaining.find((r) => r.ready) || remaining[0])?.owner_id || "",
            );
          }}
        />
      </div>
      {kinds.length > 0 && (
        <small className="muted archive-kind">
          {t("archiveContains", {
            kind: kinds.map((kind) => t(`artifact_${kind}`)).join(" / "),
          })}
        </small>
      )}
      <p className="configuration-context muted">{t("archiveReferenceHint")}</p>
      {!quick &&
        module.setup?.initialize_action &&
        matchesConditions(module.setup.initialize_when || {}, values) && (
          <ModuleInitialization
            key={profileId}
            module={module}
            settings={values}
            profileId={profileId}
            run={async (p, v) => {
              await save();
              return run(p, v);
            }}
          />
        )}
      {!quick &&
        module.actions
          .filter((a) => a.id === "validate_artifact")
          .map((action) => (
            <ActionForm
              key={action.id + profileId}
              module={module}
              action={action}
              profiles={[]}
              assets={assets}
              profileId={profileId}
              boundProfile
              disabled={disabled || !selected?.ready}
              run={async (p, v) => {
                await save();
                return run(p, v);
              }}
            />
          ))}
      {Object.keys(schema.properties || {}).length > 0 && (
        <details
          className="archive-overrides"
          open={
            Object.keys(schema.properties || {}).some((key) => !!values[key]) ||
            undefined
          }
        >
          <summary>{t("advancedModelSources")}</summary>
          <p className="configuration-context muted">
            {t("advancedModelSourcesHint")}
          </p>
          <Fields
            schema={schema}
            values={values}
            set={edit}
            profiles={[]}
            assets={assets}
            assetOptions={options}
            disabled={disabled}
            compact={quick}
          />
        </details>
      )}
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
    </section>
  );
  return layout(editor(false), editor(true));
}
