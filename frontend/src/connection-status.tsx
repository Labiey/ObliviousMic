import { useLocale } from "./i18n";
import type { GraphStatus, Metrics, Workspace } from "./types";

export function graphReadyForStart({
  connected,
  status,
  metrics,
  workspace,
  applying,
}: {
  connected: boolean;
  status: GraphStatus | null;
  metrics: Metrics | null;
  workspace: Workspace | null;
  applying: boolean;
}): boolean {
  if (!connected || !status || !metrics || !workspace || applying) return false;
  // The light describes the applied main, not whether preview has edits.
  if (
    !["applied", "saved_not_applied"].includes(status.state) ||
    metrics.active_revision <= 0
  )
    return false;
  if (
    status.workspace_profile_id !== workspace.active_profile_id ||
    (metrics.workspace_profile_id ?? null) !== workspace.active_profile_id ||
    status.configuration_revision !== workspace.configuration.revision
  )
    return false;
  if (!["running", "ready", "idle"].includes(metrics.runtime.state))
    return false;
  if (
    metrics.transactions?.some((tx) =>
      ["COMMIT_REQUESTED", "SWITCHING", "VERIFYING"].includes(tx.state),
    )
  )
    return false;
  const host = metrics.requires_named_device_controls
    ? metrics.endpoint_devices
    : metrics.devices;
  return (
    !host?.cleanup_pending &&
    !["error", "starting", "stopping"].includes(host?.state)
  );
}

export function ServiceConnection({ connected }: { connected: boolean }) {
  const { t } = useLocale();
  return (
    <div className="connection" role="status" aria-live="polite">
      <span className={`dot${connected ? "" : " red"}`} aria-hidden="true" />
      {t(connected ? "connected" : "localConnectionDisconnected")}
    </div>
  );
}

export function GraphReadyLight({ ready }: { ready: boolean }) {
  const { t } = useLocale();
  const label = t(ready ? "currentGraphReady" : "currentGraphNotReady");
  return (
    <span
      className={`dot${ready ? "" : " red"}`}
      role="img"
      aria-label={label}
      title={label}
    />
  );
}
