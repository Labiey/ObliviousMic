import { useLocale } from "./i18n";
import type { GraphStatus, Metrics, Routes } from "./types";
import type { Graph } from "./graph";

export function hasUnsavedGraphChanges(
  graph: Graph,
  saved: Graph,
  routes: Routes,
  savedRoutes: Routes,
  pendingTables: boolean,
) {
  function sorted(value: unknown): unknown {
    if (Array.isArray(value)) return value.map(sorted);
    if (value && typeof value === "object")
      return Object.fromEntries(
        Object.entries(value)
          .sort(([a], [b]) => a.localeCompare(b))
          .map(([k, v]) => [k, sorted(v)]),
      );
    return value;
  }
  function owned(value: Graph) {
    return {
      ...value,
      nodes: value.nodes.map((node) => {
        if (!node.preset_id) return node;
        const { settings, ...reference } = node;
        return reference;
      }),
    };
  }
  return (
    pendingTables ||
    JSON.stringify(sorted(owned(graph))) !==
      JSON.stringify(sorted(owned(saved))) ||
    JSON.stringify(sorted(routes)) !== JSON.stringify(sorted(savedRoutes))
  );
}

export function hasProcessingGraphChanges(
  graph: Graph,
  saved: Graph,
  routes: Routes,
  savedRoutes: Routes,
  pendingTables: boolean,
) {
  const processing = (value: Graph): Graph => ({
    ...value,
    revision: 0,
    nodes: value.nodes.map(({ position, ...node }) => node),
  });
  return hasUnsavedGraphChanges(
    processing(graph),
    processing(saved),
    routes,
    savedRoutes,
    pendingTables,
  );
}

export function previewStateKey(
  status: GraphStatus | null,
  dirty: boolean,
  applying: boolean,
  layoutOnly = false,
) {
  if (dirty) return layoutOnly ? "previewLayoutEditing" : "previewEditing";
  if (applying || status?.state === "applying") return "previewApplying";
  if (!status) return "previewChecking";
  return status.state === "applied" ? "previewMatchesMain" : "previewSaved";
}
export function mainStateKey(metrics: Metrics | null, applying = false) {
  if (
    applying ||
    metrics?.transactions?.some((t) =>
      ["COMMIT_REQUESTED", "SWITCHING", "VERIFYING"].includes(t.state),
    )
  )
    return "mainApplying";
  if (!metrics) return "previewChecking";
  if (metrics.runtime.state === "safe") return "safe";
  return metrics.active_revision > 0 ? "mainApplied" : "mainNotApplied";
}
export function GraphState({
  status,
  dirty,
  applying,
  metrics,
  layoutOnly = false,
}: {
  status: GraphStatus | null;
  dirty: boolean;
  applying: boolean;
  metrics: Metrics | null;
  layoutOnly?: boolean;
}) {
  const { t } = useLocale();
  const mainKey =
    !applying && ["applied", "saved_not_applied"].includes(status?.state || "")
      ? "mainApplied"
      : mainStateKey(metrics, applying);
  return (
    <div className="graph-state" role="status" aria-label={t("graphState")}>
      <span
        className="pill"
        title={t(layoutOnly ? "saveLayoutHint" : "previewStateHint")}
      >
        preview · {t(previewStateKey(status, dirty, applying, layoutOnly))}
      </span>
      <span className="pill" title={t("mainStateHint")}>
        main · {t(mainKey)}
      </span>
    </div>
  );
}
