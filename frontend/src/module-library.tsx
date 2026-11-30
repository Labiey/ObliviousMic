import { useState } from "react";
import { useLocale } from "./i18n";
import { Fields } from "./forms";
import { api, upload } from "./api";
import type { Graph, Module } from "./graph";
import type { Profile, Asset, Job } from "./types";
import { PackageCatalog } from "./package-catalog";
import { InstalledModuleCard } from "./installed-module-card";
import { ModuleRemovalDialog } from "./module-removal-dialog";
import { ModuleMaintenancePanel } from "./module-maintenance-panel";
import type { useOfficialModuleCatalog } from "./use-official-module-catalog";
export function ModuleLibrary({
  view,
  catalog,
  jobs = [],
  modules,
  packages,
  profiles,
  assets,
  add,
  openSettings,
  reset,
  remove,
  graph,
  run,
  refresh,
  safe,
}: {
  view: "installed" | "install";
  catalog: ReturnType<typeof useOfficialModuleCatalog>;
  jobs?: Job[];
  modules: Module[];
  packages: Record<string, any>[];
  profiles: Profile[];
  assets: Asset[];
  add: (m: Module) => void;
  openSettings: (m: Module) => void;
  reset: (m: Module) => Promise<any>;
  remove: (m: Module, confirmation: string) => Promise<any>;
  graph: Graph;
  run: (p: string, v: any) => Promise<any>;
  refresh: () => Promise<any>;
  safe: (f: () => Promise<any>) => Promise<any>;
}) {
  const { t } = useLocale();
  const { entries, loading, catalogError, reload: reloadCatalog } = catalog;
  const maintenanceBusy = jobs.some(
    (j) =>
      j.kind === "module_update_all" && ["queued", "running"].includes(j.state),
  );
  const [pending, setPending] = useState("");
  const unavailable = packages.flatMap((p) =>
    p.active &&
    p.unavailable_module &&
    !modules.some((m) => m.manifest.module_id === p.module_id)
      ? [p.unavailable_module as Module]
      : [],
  );
  const [removing, setRemoving] = useState<Module | null>(null);
  async function operate(m: Module, operation: (m: Module) => Promise<any>) {
    setPending(m.manifest.module_id);
    try {
      await operation(m);
    } finally {
      setPending("");
    }
  }
  const [trusted, setTrusted] = useState(false),
    [info, setInfo] = useState<Record<string, unknown>>({
      module_id: "org.obliviousmic.campplus",
      source_model_id: "",
      sha256: "",
      license: "",
      source_url: "",
    });
  async function submit(
    file: File,
    kind: string,
    path: string,
    values: Record<string, unknown>,
  ) {
    const { file_id } = await upload(file, kind);
    try {
      await run(path, { ...values, file_id });
    } catch (e) {
      await api("uploads/" + file_id, "DELETE");
      throw e;
    }
  }
  return (
    <>
      {removing && (
        <ModuleRemovalDialog
          module={removing}
          graph={graph}
          close={() => setRemoving(null)}
          remove={(confirmation) =>
            operate(removing, () => remove(removing, confirmation))
          }
        />
      )}
      {view === "install" && (
        <PackageCatalog packages={packages} run={run} jobs={jobs} />
      )}
      {view === "installed" && (
        <>
          <ModuleMaintenancePanel
            entries={entries}
            packages={packages}
            modules={modules}
            graph={graph}
            jobs={jobs}
            run={run}
            refresh={refresh}
            safe={safe}
            reload={reloadCatalog}
            loading={loading}
            busy={!!pending}
            updateUnavailable={catalogError}
          />
          {catalogError && (
            <p className="error" role="alert">
              {t("catalogUnavailable")}
            </p>
          )}
          <div
            className="cards catalog-cards installed-module-cards"
            data-ui="installed-modules"
          >
            {[...modules, ...unavailable].map((m) => (
              <InstalledModuleCard
                key={m.manifest.module_id}
                module={m}
                entry={entries.find(
                  (item) => item.module_id === m.manifest.module_id,
                )}
                packages={packages}
                graph={graph}
                busy={!!pending || maintenanceBusy}
                add={() => add(m)}
                openSettings={() => openSettings(m)}
                reset={() => operate(m, reset)}
                remove={() => setRemoving(m)}
                activate={(version) =>
                  operate(m, async () => {
                    await safe(async () => {
                      await api(
                        `modules/${m.manifest.module_id}/versions/${version}/activate`,
                        "POST",
                        {},
                      );
                      await refresh();
                    });
                  })
                }
                uninstall={(version) =>
                  operate(m, async () => {
                    await safe(async () => {
                      await api(
                        `modules/${m.manifest.module_id}/versions/${version}`,
                        "DELETE",
                      );
                      await refresh();
                    });
                  })
                }
              />
            ))}
          </div>
        </>
      )}
      {view === "install" && (
        <details className="panel form-panel advanced-settings">
          <summary>{t("installModule")}</summary>
          <p>{t("trustedHint")}</p>
          <label className="checkbox">
            <input
              type="checkbox"
              checked={trusted}
              onChange={(e) => setTrusted(e.target.checked)}
            />
            {t("trust")}
          </label>
          <input
            type="file"
            aria-label={t("moduleArchive")}
            accept=".zip"
            disabled={!trusted}
            onChange={(e) => {
              const file = e.target.files?.[0];
              if (file)
                safe(() =>
                  submit(file, "bundle", "packages/install", { trusted }),
                );
            }}
          />
        </details>
      )}
      {view === "installed" && (
        <details className="panel form-panel advanced-settings">
          <summary>{t("importAsset") + " · " + t("advancedSettings")}</summary>
          <Fields
            schema={{
              properties: Object.fromEntries(
                Object.keys(info).map((k) => [k, { type: "string" }]),
              ),
              required: Object.keys(info),
            }}
            values={info}
            set={setInfo}
            profiles={profiles}
            assets={assets}
          />
          <input
            type="file"
            aria-label={t("publicModel")}
            accept=".onnx"
            onChange={(e) => {
              const file = e.target.files?.[0];
              if (file) safe(() => submit(file, "model", "assets", info));
            }}
          />
          <small>{t("assetHint")}</small>
          {assets.map((a) => (
            <p className="asset-row" key={a.sha256}>
              {a.source_model_id}
              <code>{a.sha256}</code>
            </p>
          ))}
        </details>
      )}
    </>
  );
}
