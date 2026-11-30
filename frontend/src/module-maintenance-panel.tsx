import { useState } from "react";
import { Download, Trash2, RefreshCw } from "lucide-react";
import { api, moduleName } from "./api";
import { useLocale } from "./i18n";
import type { Graph, Module } from "./graph";
import type { Job } from "./types";
import type { CatalogEntry } from "./catalog-presentation";
import {
  availableModuleUpdates,
  olderModulePackages,
  protectedModuleVersions,
  maintenanceReasons,
  type MaintenanceResult,
} from "./module-maintenance";

export function ModuleMaintenanceResult({
  result,
}: {
  result: MaintenanceResult;
}) {
  const { t, language } = useLocale();
  return (
    <section className="panel module-maintenance-result" role="status">
      <strong>
        {t(result.removed ? "moduleCleanupSummary" : "moduleUpdateSummary", {
          count: (result.removed || result.updated || []).length,
          skipped: result.skipped.length,
          failed: result.failed.length,
        })}
      </strong>
      {!!(result.skipped.length + result.failed.length) && (
        <details>
          <summary>{t("moduleMaintenanceDetails")}</summary>
          {[...result.skipped, ...result.failed].map((row, index) => (
            <p key={index}>
              {moduleName(row.module_id, language)}{" "}
              {row.version && `v${row.version}`} ·{" "}
              {t(
                maintenanceReasons[row.reason || ""] ||
                  "moduleMaintenanceFailed",
              )}
            </p>
          ))}
        </details>
      )}
    </section>
  );
}

export function ModuleMaintenancePanel({
  entries,
  packages,
  modules,
  graph,
  jobs,
  run,
  refresh,
  safe,
  reload,
  loading,
  busy = false,
  updateUnavailable = false,
}: {
  entries: CatalogEntry[];
  packages: Record<string, any>[];
  modules: Module[];
  graph: Graph;
  jobs: Job[];
  run: (p: string, v: any) => Promise<any>;
  refresh: () => Promise<any>;
  safe: (f: () => Promise<any>) => Promise<any>;
  reload: () => Promise<void>;
  loading: boolean;
  busy?: boolean;
  updateUnavailable?: boolean;
}) {
  const { t } = useLocale();
  const [pending, setPending] = useState(false);
  const [cleanup, setCleanup] = useState<MaintenanceResult | null>(null);
  const [jobId, setJobId] = useState<string | null>(null);
  const updates = availableModuleUpdates(entries, packages).length;
  const old = olderModulePackages(packages).length;
  const activeJobs = jobs.some((j) => ["queued", "running"].includes(j.state));
  const tracked = jobs.find((j) => j.job_id === jobId);
  const result =
    cleanup ||
    (tracked &&
      !["queued", "running"].includes(tracked.state) &&
      (tracked.result as MaintenanceResult));
  const locked = pending || busy || activeJobs;
  async function operate(operation: () => Promise<void>) {
    setPending(true);
    try {
      await safe(operation);
    } finally {
      setPending(false);
    }
  }
  return (
    <>
      <section className="panel module-maintenance-toolbar">
        <div className="module-maintenance-buttons">
          <button
            disabled={locked || loading || updateUnavailable || !updates}
            title={t("moduleUpdateAllHint")}
            onClick={() =>
              operate(async () => {
                setCleanup(null);
                const record = await run("modules/update-all", {
                  trusted: true,
                });
                setJobId(record.job_id);
              })
            }
          >
            <Download size={16} />
            {t("moduleUpdateAll")} <span className="pill">{updates}</span>
          </button>
          <button
            className="secondary"
            disabled={locked || !old}
            title={t("moduleCleanupHint")}
            onClick={() =>
              operate(async () => {
                setJobId(null);
                const result = await api("modules/cleanup-old", "POST", {
                  protected_versions: protectedModuleVersions(graph, modules),
                });
                setCleanup(result);
                await refresh();
              })
            }
          >
            <Trash2 size={16} />
            {t("moduleCleanupOld")} <span className="pill">{old}</span>
          </button>
          <button
            className="text"
            disabled={pending || loading || busy}
            onClick={reload}
          >
            <RefreshCw size={15} />
            {t("refreshCatalog")}
          </button>
        </div>
        <p>{t("moduleMaintenanceHint")}</p>
        {activeJobs && <small>{t("moduleMaintenanceBusy")}</small>}
      </section>
      {result && <ModuleMaintenanceResult result={result} />}
    </>
  );
}
