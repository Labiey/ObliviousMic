import { moduleLabel } from "./catalog-presentation";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { api } from "./api";
import { ConfigurationActions } from "./configuration-actions";
import { Fields, ActionForm } from "./forms";
import { defaults, type Module } from "./graph";
import { useLocale } from "./i18n";
import { ModelArchives } from "./model-archives";
import {
  matchesConditions,
  visibleSchema,
  numericFieldInvalid,
} from "./module-configuration";
import { useAssetOptions } from "./asset-options";
import {
  presetErrorKey,
  type ParameterPreset,
  type PresetBinding,
} from "./parameter-presets";
import type { Asset } from "./types";
import type { NodeParameterLayout } from "./node-parameters";

export function ModuleSettings({
  module,
  assets,
  binding,
  edit,
  save,
  hot,
  hotBlockReason,
  run,
  node = false,
  layout,
}: {
  module: Module;
  assets: Asset[];
  binding: PresetBinding;
  edit: (values: Record<string, unknown>, version: string) => void;
  save: (version: string) => Promise<unknown>;
  hot?: (version: string) => Promise<unknown>;
  hotBlockReason?: string | null;
  run: (path: string, values: any) => Promise<any>;
  node?: boolean;
  layout?: NodeParameterLayout;
}) {
  const { language, t } = useLocale();
  const [tables, setTables] = useState<ParameterPreset[]>([]),
    [busy, setBusy] = useState(false);
  const [error, setError] = useState(""),
    [notice, setNotice] = useState("");
  const alive = useRef(true),
    latest = useRef(binding);
  latest.current = binding;
  const path = `modules/${module.manifest.module_id}/presets`;
  const query = `?version=${encodeURIComponent(module.manifest.module_version)}`;
  const record = binding.record;
  async function load(id: string) {
    const result = await api(`${path}/${id}${query}&private=true`);
    if (alive.current) latest.current.link(result);
  }
  async function refresh() {
    const response = await api(path + query);
    if (!alive.current) return;
    setTables(response.presets);
    const id =
      latest.current.id ||
      module.default_preset_id ||
      response.presets.find((p: ParameterPreset) => p.compatible)?.preset_id;
    if (id) {
      const result = await api(`${path}/${id}${query}&private=true`);
      if (alive.current) {
        if (latest.current.id && latest.current.id !== id) return;
        if (latest.current.id === id) latest.current.remember(result);
        else latest.current.link(result);
      }
    }
  }
  useEffect(() => {
    alive.current = true;
    refresh().catch((e) => {
      if (alive.current) setError(String(e));
    });
    return () => {
      alive.current = false;
    };
  }, [path, query, module.readiness]);
  useEffect(() => {
    setNotice("");
  }, [record?.preset_id, record?.name]);
  function trackManagement(operation: () => Promise<unknown>) {
    const task = operation();
    latest.current.track?.(task);
    return task;
  }
  function perform(operation: () => Promise<unknown>) {
    const task = performOperation(operation);
    latest.current.track?.(task);
    return task;
  }
  async function performOperation(operation: () => Promise<unknown>) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await operation();
    } catch (e) {
      if (alive.current)
        setError(presetErrorKey(e) ? t(presetErrorKey(e)!) : String(e));
    } finally {
      if (alive.current) setBusy(false);
    }
  }
  const values = { ...defaults(module.settings_schema), ...record?.settings };
  const visible = visibleSchema(module.settings_schema, values);
  const hasArchives =
    !!module.setup?.artifacts?.length || !!module.setup?.initialize_action;
  const isArchiveField = (key: string) =>
    hasArchives &&
    ["model_path", "embedding_path", "model_asset"].includes(key);
  const schema = {
    ...visible,
    properties: Object.fromEntries(
      Object.entries(visible.properties || {}).filter(
        ([key, p]) =>
          p.format !== "profile_id" &&
          !isArchiveField(key) &&
          !(
            p.private &&
            module.setup?.settings_bindings?.[key]?.source === "resource"
          ),
      ),
    ),
  };
  const archiveSchema = {
    ...visible,
    properties: Object.fromEntries(
      Object.entries(visible.properties || {}).filter(([key]) =>
        isArchiveField(key),
      ),
    ),
  };
  const options = useAssetOptions(
    module,
    String(values.profile_id || ""),
    undefined,
    true,
  );
  const hasHot = Object.values(schema.properties || {}).some(
    (p) => p.apply_policy === "hot",
  );
  const invalidNumbers = Object.entries(schema.properties || {}).some(
    ([key, p]) => numericFieldInvalid(p, values[key] ?? p.default),
  );
  const feedback = (
    <>
      {notice && !binding.dirty && <p role="status">{notice}</p>}
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
    </>
  );
  const editor = (archives: ReactNode, quick = false) => (
    <div
      className={`module-settings-editor${node ? " node-table-editor" : ""}`}
    >
      {archives}
      <section className="panel form-panel parameter-table-editor">
        <div className="detail-heading">
          <h3>{node ? moduleLabel(module, language) : t("parameterTables")}</h3>
          <span className="pill">v{module.manifest.module_version}</span>
        </div>
        {!quick && module.manifest.module_id === "core.volume" && (
          <p>{t("volumeModuleDescription")}</p>
        )}
        <div className="parameter-table-toolbar">
          <label className="configuration-picker parameter-table-picker">
            <span>{t("selectParameterTable")}</span>
            <select
              aria-label={t("selectParameterTable")}
              disabled={busy}
              value={binding.id || ""}
              onChange={(e) => perform(() => load(e.target.value))}
            >
              {!binding.id && <option value="">{t("loading")}</option>}
              {binding.id &&
                !tables.some((p) => p.preset_id === binding.id) && (
                  <option value={binding.id}>
                    {record?.name || binding.id}
                  </option>
                )}
              {tables.map((p) => (
                <option
                  key={p.preset_id}
                  value={p.preset_id}
                  disabled={!p.compatible}
                >
                  {p.name}
                  {p.compatible ? "" : " · " + t("presetIncompatibleShort")}
                </option>
              ))}
            </select>
          </label>
          {!quick && (
            <ConfigurationActions
              kind="table"
              name={record?.name || ""}
              disabled={busy || !record}
              deleteBlocked={
                tables.length <= 1 ? "lastParameterTable" : undefined
              }
              explainError={(e) =>
                presetErrorKey(e) ? t(presetErrorKey(e)!) : String(e)
              }
              create={(name) =>
                trackManagement(async () => {
                  const created = await api(path, "POST", {
                    name,
                    version: module.manifest.module_version,
                  });
                  if (!alive.current) return;
                  latest.current.link(created);
                  await refresh();
                })
              }
              rename={(name) =>
                trackManagement(async () => {
                  const result = await api(
                    `${path}/${record!.preset_id}`,
                    "PATCH",
                    {
                      expected_revision: record!.revision,
                      change: { name },
                    },
                  );
                  latest.current.remember(
                    {
                      ...record!,
                      name: result.name,
                      revision: result.revision,
                    },
                    true,
                  );
                  await refresh();
                })
              }
              remove={() =>
                trackManagement(async () => {
                  await api(`${path}/${record!.preset_id}`, "DELETE", {
                    expected_revision: record!.revision,
                  });
                  const response = await api(path + query);
                  setTables(response.presets);
                  const next = response.presets.find(
                    (p: ParameterPreset) => p.compatible,
                  );
                  if (next) await load(next.preset_id);
                })
              }
            />
          )}
          {binding.dirty && (
            <span className="pill" role="status">
              {t("previewEditing")}
            </span>
          )}
        </div>
        {!quick && (
          <>
            <p className="configuration-context muted">
              {t(node ? "nodeTableHint" : "moduleTableHint")}
            </p>
            {node && hasHot && hot && (
              <p className="muted">{t("livePresetSwitchHint")}</p>
            )}
            {tables.length <= 1 && (
              <small className="configuration-limit muted">
                {t("lastParameterTable")}
              </small>
            )}
          </>
        )}
        {record && (
          <>
            <Fields
              schema={schema}
              values={values}
              set={(values) => edit(values, module.manifest.module_version)}
              profiles={[]}
              assets={assets}
              assetOptions={options}
              disabled={busy}
              compact={quick}
            />
            <div className="detail-actions">
              <button
                disabled={busy || invalidNumbers}
                onClick={() =>
                  perform(async () => {
                    await save(module.manifest.module_version);
                    setNotice(t("tableSettingsSaved"));
                  })
                }
              >
                {t("saveSettings")}
              </button>
              {hasHot && hot && (
                <button
                  disabled={busy || invalidNumbers || !!hotBlockReason}
                  title={hotBlockReason ? t(hotBlockReason) : undefined}
                  className="secondary"
                  onClick={() =>
                    perform(() => hot(module.manifest.module_version))
                  }
                >
                  {t("saveAndUpdateHot")}
                </button>
              )}
              {!quick && hasHot && hot && hotBlockReason && (
                <small>{t(hotBlockReason)}</small>
              )}
              {quick && feedback}
            </div>
            {!quick &&
              module.actions
                .filter(
                  (a) =>
                    a.id !== module.setup?.initialize_action &&
                    !(hasArchives && a.id === "validate_artifact"),
                )
                .map((action) => (
                  <ActionForm
                    key={action.id + record.preset_id}
                    module={module}
                    action={action}
                    profiles={[]}
                    assets={assets}
                    profileId={String(values.profile_id || "")}
                    boundProfile={!!values.profile_id}
                    run={run}
                  />
                ))}
          </>
        )}
        {(!quick || !record) && feedback}
      </section>
    </div>
  );
  const renderEditor: NodeParameterLayout = (
    archives,
    quickArchives = archives,
  ) =>
    layout
      ? layout(editor(archives), editor(quickArchives, true))
      : editor(archives);

  if (!hasArchives) return renderEditor(null);
  return (
    <ModelArchives
      module={module}
      values={values}
      schema={archiveSchema}
      assets={assets}
      options={options}
      edit={(values) => edit(values, module.manifest.module_version)}
      save={() => save(module.manifest.module_version)}
      run={run}
      disabled={busy}
      enabled={
        !!record &&
        matchesConditions(module.setup?.initialize_when || {}, values)
      }
      layout={renderEditor}
    />
  );
}
