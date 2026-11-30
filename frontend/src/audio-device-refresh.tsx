import { useState } from "react";
import { RefreshCw } from "lucide-react";
import { useLocale } from "./i18n";
import type { DeviceSelection, Job, Metrics } from "./types";

export type DeviceRefresh = {
  devices: Record<string, any>[];
};

export function parseDeviceSelection(value: string): DeviceSelection {
  return value || null;
}

export function deviceRefreshBlocked(
  metrics: Metrics | null,
  jobs: Job[] = [],
) {
  return (
    [metrics?.devices, metrics?.endpoint_devices].some(
      (host) =>
        host &&
        (["running", "starting", "stopping"].includes(host.state) ||
          host.cleanup_pending),
    ) ||
    jobs.some(
      (job) =>
        ["queued", "running"].includes(job.state) &&
        [
          "device_start",
          "device_stop",
          "endpoint_device_start",
          "endpoint_device_stop",
          "graph_transaction",
        ].includes(job.kind),
    )
  );
}

export function AudioDeviceRefresh({
  disabled,
  refresh,
  reloadGraph,
}: {
  disabled: boolean;
  refresh?: () => Promise<unknown>;
  reloadGraph?: () => void;
}) {
  const { t } = useLocale();
  const [busy, setBusy] = useState(false);
  return (
    <div className="detail-actions">
      <button
        className="secondary"
        disabled={disabled || busy || !refresh}
        title={disabled ? t("refreshAudioDevicesStopHint") : undefined}
        onClick={async () => {
          setBusy(true);
          try {
            await refresh?.();
          } finally {
            setBusy(false);
          }
        }}
      >
        <RefreshCw size={15} />
        {t(busy ? "refreshingAudioDevices" : "refreshAudioDevices")}
      </button>
      {reloadGraph && (
        <button type="button" className="secondary" onClick={reloadGraph}>
          <RefreshCw size={15} aria-hidden="true" />
          {t("reload")}
        </button>
      )}
      {disabled && <small>{t("refreshAudioDevicesStopHint")}</small>}
    </div>
  );
}
