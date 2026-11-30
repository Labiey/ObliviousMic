import type { Metrics } from "./types";
import { useLocale } from "./i18n";

export function liveParameterBlockReason(
  metrics: Metrics | null | undefined,
  nodeId: string,
): string | null {
  if (!metrics) return "liveParametersUnknown";
  if (
    metrics.transactions?.some((tx) =>
      ["COMMIT_REQUESTED", "SWITCHING", "VERIFYING"].includes(tx.state),
    )
  )
    return "liveParametersSwitching";
  if (metrics.runtime.state === "idle") return "liveParametersStopped";
  if (["safe", "failed", "disposed"].includes(metrics.runtime.state))
    return "liveParametersInactive";
  if (
    !metrics.runtime.nodes?.some((node: { id: string }) => node.id === nodeId)
  )
    return "liveParametersNotApplied";
  return null;
}

export function LiveParameterButton({
  metrics,
  nodeId,
  update,
}: {
  metrics?: Metrics | null;
  nodeId: string;
  update: () => void;
}) {
  const { t } = useLocale();
  const reason = liveParameterBlockReason(metrics, nodeId);
  return (
    <div className="live-parameter-update">
      <button
        className="secondary"
        disabled={!!reason}
        title={reason ? t(reason) : undefined}
        onClick={update}
      >
        {t("saveAndUpdateHot")}
      </button>
      {reason && <small>{t(reason)}</small>}
    </div>
  );
}
