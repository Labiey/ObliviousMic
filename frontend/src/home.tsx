import { useState, type ReactNode } from "react";
import { AudioLines, Play, Square, Plus, UserRound } from "lucide-react";
import { useLocale } from "./i18n";
import { mainStateKey } from "./graph-status";
import { RuntimeFailure } from "./runtime-failure";
import { moduleErrorKey } from "./module-errors";
import { AudioDeviceOptions } from "./audio-device-options";
import {
  AudioDeviceRefresh,
  deviceRefreshBlocked,
  parseDeviceSelection,
} from "./audio-device-refresh";
import { DeviceLevels } from "./device-levels";
import { IdentityMonitor } from "./identity-monitor";
import { ModuleLiveControls } from "./live-controls";
import type { Module } from "./graph";
import type {
  Workspace,
  WorkspaceSummary,
  Routes,
  Metrics,
  SystemInfo,
} from "./types";
export function Home({
  workspace,
  profiles,
  routes,
  setRoutes,
  devices,
  metrics,
  system,
  switchProfile,
  createProfile,
  saveRoutes,
  device,
  saveConfig,
  dirty,
  busy,
  endpointControls,
  refreshDevices,
  reloadGraph,
  refreshLocked = false,
}: {
  workspace: Workspace | null;
  profiles: WorkspaceSummary[];
  routes: Routes;
  setRoutes: (r: Routes) => void;
  devices: Record<string, any>[];
  metrics: Metrics | null;
  system: SystemInfo | null;
  switchProfile: (id: string | null) => void;
  createProfile: (name: string) => void;
  saveRoutes: () => void;
  device: (start: boolean) => void;
  saveConfig: () => void;
  dirty: boolean;
  busy: boolean;
  endpointControls?: ReactNode;
  refreshDevices?: () => Promise<unknown>;
  reloadGraph?: () => void;
  refreshLocked?: boolean;
}) {
  const { t } = useLocale();
  const [name, setName] = useState("");
  return (
    <>
      {metrics?.requires_named_device_controls ? (
        endpointControls
      ) : (
        <section className="panel routes">
          <div className="panel-top">
            <div>
              <AudioLines size={16} />
              <strong>{t("routes")}</strong>
            </div>
            <span className="muted">{metrics?.devices.state || "stopped"}</span>
          </div>
          <div className="route-body">
            <AudioDeviceRefresh
              disabled={busy || refreshLocked || deviceRefreshBlocked(metrics)}
              refresh={refreshDevices}
              reloadGraph={reloadGraph}
            />
            {(["input", "output"] as const).map((direction) => {
              const rateKey =
                direction === "input" ? "sample_rate" : "output_sample_rate";
              const channelKey =
                direction === "input" ? "channels" : "output_channels";
              return (
                <div className="route-direction" key={direction}>
                  <label>
                    {t(direction === "input" ? "inputDevice" : "outputDevice")}
                    <select
                      aria-label={t(
                        direction === "input" ? "inputDevice" : "outputDevice",
                      )}
                      value={routes[`${direction}_device`] ?? ""}
                      disabled={busy}
                      onChange={(e) =>
                        setRoutes({
                          ...routes,
                          [`${direction}_device`]: parseDeviceSelection(
                            e.target.value,
                          ),
                        })
                      }
                    >
                      <option value="">{t("systemDefault")}</option>
                      <AudioDeviceOptions
                        devices={devices}
                        direction={direction}
                        selected={routes[`${direction}_device`]}
                        showAll={workspace?.preferences.show_all_devices}
                      />
                    </select>
                  </label>
                  <label>
                    {t(direction === "input" ? "inputRate" : "outputRate")}
                    <select
                      aria-label={t(
                        direction === "input" ? "inputRate" : "outputRate",
                      )}
                      value={routes[rateKey]}
                      onChange={(e) =>
                        setRoutes({
                          ...routes,
                          [rateKey]: Number(e.target.value),
                        })
                      }
                    >
                      {[8000, 16000, 24000, 44100, 48000, 96000, 192000].map(
                        (rate) => (
                          <option key={rate} value={rate}>
                            {rate} Hz
                          </option>
                        ),
                      )}
                    </select>
                  </label>
                  <label>
                    {t(
                      direction === "input"
                        ? "inputChannels"
                        : "outputChannels",
                    )}
                    <select
                      aria-label={t(
                        direction === "input"
                          ? "inputChannels"
                          : "outputChannels",
                      )}
                      value={routes[channelKey]}
                      onChange={(e) =>
                        setRoutes({
                          ...routes,
                          [channelKey]: Number(e.target.value),
                        })
                      }
                    >
                      {[1, 2, 4, 8].map((n) => (
                        <option key={n} value={n}>
                          {n}
                        </option>
                      ))}
                    </select>
                  </label>
                </div>
              );
            })}
          </div>
          <div className="route-actions">
            <button
              className="secondary"
              disabled={busy || metrics?.devices.state === "running"}
              onClick={saveRoutes}
            >
              {t("saveRoutes")}
            </button>
            <button
              disabled={busy || metrics?.devices.state === "running"}
              onClick={() => device(true)}
            >
              <Play size={14} />
              {t("start")}
            </button>
            <button
              className="secondary"
              disabled={busy}
              onClick={() => device(false)}
            >
              <Square size={14} />
              {t("stop")}
            </button>
          </div>
          <small>{t("routeHint")}</small>
          {metrics?.devices.error && (
            <p className="error">
              <RuntimeFailure
                failure={metrics.devices.failure}
                error={metrics.devices.error}
              />
            </p>
          )}
          <div className="route-live-controls">
            <ModuleLiveControls
              metrics={metrics}
              running={metrics?.devices.state === "running"}
            />
          </div>
        </section>
      )}
      <section className="panel form-panel">
        <h3>{t("systemInfo")}</h3>
        <dl className="system-grid">
          {[
            ["version", system?.version],
            ["moduleApi", system?.module_api],
            ["os", system?.os],
            ["architecture", system?.architecture],
            ["processor", system?.processor],
            ["cores", system?.logical_cpus],
            ["Python", system?.python],
            [
              "currentProfile",
              profiles.find(
                (p) => p.profile_id === workspace?.active_profile_id,
              )?.name || t("defaultWorkspace"),
            ],
          ].map(([key, value]) => (
            <div key={String(key)}>
              <dt>{t(String(key))}</dt>
              <dd>{value ?? "—"}</dd>
            </div>
          ))}
        </dl>
      </section>
    </>
  );
}
export function RuntimeMonitor({
  metrics,
  devices = [],
  routes,
  modules = [],
}: {
  metrics: Metrics | null;
  devices?: Record<string, any>[];
  routes?: Routes;
  modules?: Module[];
}) {
  const { t } = useLocale();
  const endpointOutputs = Object.values(
    metrics?.endpoint_devices?.outputs || {},
  ) as {
    queued_frames: number;
    underruns: number;
  }[];
  return (
    <>
      <div className="stats">
        <div>
          <small>{t("status")}</small>
          <strong>
            <span
              className={
                "dot " + (metrics?.runtime.state === "safe" ? "amber" : "")
              }
            />
            {metrics?.runtime.state === "safe"
              ? t("safe")
              : metrics?.devices.state === "running" ||
                  metrics?.endpoint_devices?.state === "running"
                ? t("running")
                : t("stopped")}
          </strong>
        </div>
        <div>
          <small>{t("graphMainState")}</small>
          <strong>{t(mainStateKey(metrics))}</strong>
        </div>
        <div>
          <small>{t("memory")}</small>
          <strong>
            {((metrics?.process?.rss_bytes || 0) / 1048576).toFixed(0)}
            <span> MB</span>
          </strong>
        </div>
        <div>
          <small>{t("buffer")}</small>
          <strong>
            {(metrics?.devices.output_buffer_frames || 0) +
              endpointOutputs.reduce(
                (sum, item) => sum + item.queued_frames,
                0,
              )}
            <span> frames</span>
          </strong>
        </div>
      </div>
      <section className="panel report">
        <h3>{t("runtimeMetrics")}</h3>
        {metrics?.runtime.nodes?.map((node: Record<string, any>) =>
          node.request_status?.error_code ? (
            <p className="notice" role="status" key={node.id}>
              {node.id} · {t("cloudRequestSkipped")} ·{" "}
              {t(
                moduleErrorKey(node.request_status.error_code) ||
                  "cloudRequestFailed",
              )}
              {" · "}
              {t("cloudFailedRequests", {
                count: node.request_status.failures,
              })}
            </p>
          ) : null,
        )}
        {routes && (
          <DeviceLevels
            devices={devices}
            routes={routes}
            named={metrics?.requires_named_device_controls}
          />
        )}
        {modules.some(
          (m) => m.manifest.module_id === "org.obliviousmic.campplus",
        ) && <IdentityMonitor />}
        <p className="metric-summary">
          CPU {(metrics?.process?.cpu_percent ?? 0).toFixed(1)}% ·{" "}
          {t("overruns")} {metrics?.devices.overruns || 0} · {t("underruns")}{" "}
          {(metrics?.devices.underruns || 0) +
            endpointOutputs.reduce((sum, item) => sum + item.underruns, 0)}{" "}
          · {t("reserved")}{" "}
          {((metrics?.resources.reserved_bytes || 0) / 1048576).toFixed(1)} MB
        </p>
        <div className="table-scroll">
          <table className="metrics-table">
            <thead>
              <tr>
                {["node", "declaredDelay", "serviceTime", "rtf", "queue"].map(
                  (key) => (
                    <th key={key}>{t(key)}</th>
                  ),
                )}
              </tr>
            </thead>
            <tbody>
              {metrics?.runtime.nodes?.map((n: Record<string, any>) => (
                <tr key={n.id}>
                  <td>{n.id}</td>
                  <td>{((n.latency_seconds || 0) * 1000).toFixed(1)} ms</td>
                  <td>
                    {["p50", "p95", "p99"]
                      .map((q) =>
                        ((n.service_time_seconds?.[q] || 0) * 1000).toFixed(2),
                      )
                      .join(" / ")}{" "}
                    ms
                  </td>
                  <td>{n.service_rtf?.p95?.toFixed(3) ?? "—"}</td>
                  <td>
                    {((n.queue_wait_seconds?.p95 || 0) * 1000).toFixed(2)} ms /{" "}
                    {n.pending_frames || 0}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <small>{t("metricHint")}</small>
      </section>
    </>
  );
}
