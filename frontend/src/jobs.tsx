import { ClipboardList, Download } from "lucide-react";
import { useLocale } from "./i18n";
import { deviceErrorKey } from "./device-errors";
import { moduleErrorKey } from "./module-errors";
import { presetErrorKey } from "./parameter-presets";
import type { Job } from "./types";
import { ModuleMaintenanceResult } from "./module-maintenance-panel";
import { MissingModuleDependencies } from "./module-installation-info";
const kinds: Record<string, string> = {
  graph_transaction: "graphJob",
  offline: "offlineJob",
  offline_endpoints: "offlineJob",
  device_start: "deviceStart",
  device_stop: "deviceStop",
  endpoint_device_start: "deviceStart",
  endpoint_device_stop: "deviceStop",
  module_install: "installJob",
  package_install: "packageInstallJob",
  module_update_all: "moduleUpdateAll",
  asset_import: "assetJob",
  module_resources: "prepareResources",
  module_resource_import: "authorizedTemplate",
  initialize: "initialize",
  enroll: "enroll",
  bake: "bake",
  validate_artifact: "validateArtifact",
};
const states: Record<string, string> = {
  queued: "jobQueued",
  running: "jobRunning",
  completed: "jobCompleted",
  failed: "jobFailed",
  cancelled: "jobCancelled",
};
export const endpointSessionJobs = new Map([
  [
    "endpoint_device_start",
    {
      targetState: "running",
      completed: "endpointSessionStarted",
      failed: "endpointSessionStartFailed",
      cancelled: "endpointSessionStartCancelled",
    },
  ],
  [
    "endpoint_device_stop",
    {
      targetState: "stopped",
      completed: "endpointSessionStopped",
      failed: "endpointSessionStopFailed",
      cancelled: "endpointSessionStopCancelled",
    },
  ],
]);
export function effectiveJobState(job: Job) {
  if (job.kind === "graph_transaction") {
    if (["REJECTED", "ROLLED_BACK", "SAFE_GRAPH"].includes(job.result?.state))
      return "failed";
    if (
      ["COMMIT_REQUESTED", "SWITCHING", "VERIFYING"].includes(job.result?.state)
    )
      return "running";
  }
  const endpointSession = endpointSessionJobs.get(job.kind);
  if (endpointSession && job.state === "completed") {
    const report = job.result;
    if (report?.state !== endpointSession.targetState) return "failed";
    if (
      job.kind === "endpoint_device_stop" &&
      (report.error === "device_stop_failed" ||
        (report.error === "file_cleanup_failed" && report.cleanup_pending))
    )
      return "failed";
  }
  return job.state;
}
export function formatJobTimestamp(
  value: string,
  language: string,
  timeZone?: string,
) {
  const date = new Date(value);
  if (!Number.isFinite(date.getTime())) return "—";
  return new Intl.DateTimeFormat(language, {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hourCycle: "h23",
    timeZone,
  }).format(date);
}
export function Jobs({
  jobs,
  cancel,
}: {
  jobs: Job[];
  cancel: (id: string) => void;
}) {
  const { t, language } = useLocale();
  let finished = 0;
  const visible = jobs
    .map((job) => {
      const state = effectiveJobState(job);
      return {
        ...job,
        state,
        phase: job.phase === job.state ? state : job.phase,
      };
    })
    .filter(
      (job) => ["queued", "running"].includes(job.state) || finished++ < 10,
    );
  return (
    <section className="panel jobs" aria-label={t("jobs")}>
      <div className="panel-top">
        <div>
          <ClipboardList size={16} aria-hidden="true" />
          <span className="pill">{visible.length}</span>
        </div>
        <span className="muted">{t("jobTimeLocal")}</span>
      </div>
      {!visible.length && <div className="empty">{t("noJobs")}</div>}
      {visible.map((j) => (
        <div className="job" key={j.job_id}>
          <div>
            <strong>{t(kinds[j.kind] || j.kind)}</strong>
            {j.target && (
              <small>
                {j.target.package_id}
                {j.target.version ? ` · v${j.target.version}` : ""}
              </small>
            )}
            <div className="job-times">
              {j.created_at ? (
                <span>
                  {t("jobCreatedAt")}{" "}
                  <time dateTime={j.created_at}>
                    {formatJobTimestamp(j.created_at, language)}
                  </time>
                </span>
              ) : j.recorded_at ? (
                <span>
                  {t("jobLegacyRecordedAt")}{" "}
                  <time dateTime={j.recorded_at}>
                    {formatJobTimestamp(j.recorded_at, language)}
                  </time>
                </span>
              ) : (
                <span>{t("jobTimeUnknown")}</span>
              )}
              {j.started_at && !j.finished_at && (
                <span>
                  {t("jobStartedAt")}{" "}
                  <time dateTime={j.started_at}>
                    {formatJobTimestamp(j.started_at, language)}
                  </time>
                </span>
              )}
              {j.finished_at && (
                <span>
                  {t("jobFinishedAt")}{" "}
                  <time dateTime={j.finished_at}>
                    {formatJobTimestamp(j.finished_at, language)}
                  </time>
                </span>
              )}
            </div>
            <small>
              {j.phase !== j.state && t(states[j.phase] || j.phase)}
              {j.error_code
                ? " · " +
                  t(
                    presetErrorKey(j.error_code) ||
                      deviceErrorKey(j.error_code) ||
                      moduleErrorKey(j.error_code) ||
                      j.error_code,
                  ) +
                  " [" +
                  j.error_code +
                  "]"
                : j.error && " · " + t(deviceErrorKey(j.error) || j.error)}
              {j.result?.state &&
                " · " +
                  (j.kind === "graph_transaction"
                    ? t(
                        {
                          COMMITTED: "graphApplied",
                          REJECTED: "graphRejected",
                          ROLLED_BACK: "graphRolledBack",
                          SAFE_GRAPH: "graphRolledBack",
                          COMMIT_REQUESTED: "graphWaiting",
                          SWITCHING: "graphWaiting",
                          VERIFYING: "graphWaiting",
                        }[j.result.state as string] || j.result.state,
                      )
                    : t(j.result.state))}
              {j.result?.error && " · " + j.result.error}
              {j.result?.failure?.node_id &&
                " · " +
                  t("runtimeFailureLocation", {
                    location: [j.result.failure.node_id, j.result.failure.port]
                      .filter(Boolean)
                      .join("."),
                  })}
            </small>
            {j.error_code === "module_dependencies_missing" && (
              <MissingModuleDependencies details={j.result} />
            )}
          </div>
          <progress value={j.progress} max={1} />
          <span className={"job-state " + j.state}>
            {t(states[j.state] || j.state)}
          </span>
          {j.kind === "module_update_all" && j.result?.updated && (
            <div className="job-maintenance-details">
              <ModuleMaintenanceResult result={j.result as any} />
            </div>
          )}
          {["queued", "running"].includes(j.state) &&
            !j.committed &&
            !j.committing && (
              <button className="text" onClick={() => cancel(j.job_id)}>
                {t("cancel")}
              </button>
            )}
          {j.result?.output_id && (
            <>
              <a
                className="text"
                href={"/api/v1/downloads/" + j.result.output_id}
                download
              >
                <Download size={14} />
                {t("downloadAudio")}
              </a>
              <a
                className="text"
                href={"/api/v1/downloads/" + j.result.report_id}
                download
              >
                {t("downloadReport")}
              </a>
            </>
          )}
          {j.state === "completed" &&
            j.kind === "offline_endpoints" &&
            Array.isArray(j.result?.outputs) &&
            j.result.outputs.map(
              (output: {
                endpoint: string;
                output_id: string;
                container: string;
              }) => (
                <a
                  className="text"
                  key={output.output_id}
                  href={"/api/v1/downloads/" + output.output_id}
                  download
                >
                  <Download size={14} />
                  {output.endpoint}.{output.container}
                </a>
              ),
            )}
          {j.state === "completed" &&
            j.kind === "offline_endpoints" &&
            Array.isArray(j.result?.outputs) && (
              <a
                className="text"
                href={"/api/v1/downloads/" + j.result.report_id}
                download
              >
                {t("downloadReport")}
              </a>
            )}
        </div>
      ))}
    </section>
  );
}
