import { useCallback, useEffect, useRef, useState } from "react";
import { RefreshCw, SlidersHorizontal } from "lucide-react";
import { api } from "./api";
import { useLocale } from "./i18n";
import type { Metrics } from "./types";

export type LocalizedText = string | Record<string, string>;

export type LiveControlStatus = {
  id: string;
  label: LocalizedText;
  state: "ready" | "starting" | "idle" | "warning" | "error";
  text?: LocalizedText;
};

export type LiveControlOption = {
  value: string | number | boolean;
  label: LocalizedText;
  disabled?: boolean;
};

export type LiveControlItem = {
  id: string;
  kind: "segmented" | "select" | "toggle" | "range";
  label: LocalizedText;
  group?: LocalizedText;
  hint?: LocalizedText;
  tone?: "default" | "danger";
  disabled?: boolean;
  value: unknown;
  options?: LiveControlOption[];
  min?: number;
  max?: number;
  step?: number;
  unit?: string;
};

export type LiveControlPanel = {
  node_id: string;
  module_id: string;
  module_version: string;
  parameter_revision: number;
  pending: boolean;
  schema_version: number;
  title: LocalizedText;
  subtitle?: LocalizedText;
  status: LiveControlStatus[];
  controls: LiveControlItem[];
};

export type LiveControlsResponse = {
  workspace_profile_id?: string | null;
  graph_id?: string | null;
  graph_revision: number;
  runtime_state: string;
  session_running: boolean;
  panels: LiveControlPanel[];
};

export function resolveLocalizedText(
  value: LocalizedText | undefined,
  language: string,
): string {
  if (!value) return "";
  if (typeof value === "string") return value;
  const direct = value[language];
  if (direct) return direct;
  const short = language.split("-")[0];
  const prefixMatch = Object.entries(value).find(([key]) =>
    key.toLowerCase().startsWith(short.toLowerCase()),
  );
  if (prefixMatch?.[1]) return prefixMatch[1];
  return (
    value.en ||
    value["zh-CN"] ||
    Object.values(value).find((item) => Boolean(item)) ||
    ""
  );
}

function groupControls(
  controls: LiveControlItem[],
  language: string,
): { title: string; items: LiveControlItem[] }[] {
  const groups: { title: string; items: LiveControlItem[] }[] = [];
  for (const control of controls) {
    const title = resolveLocalizedText(control.group, language);
    const existing = groups.find((entry) => entry.title === title);
    if (existing) {
      existing.items.push(control);
    } else {
      groups.push({ title, items: [control] });
    }
  }
  return groups;
}

function encodeOptionValue(value: string | number | boolean): string {
  return JSON.stringify(value);
}

function decodeOptionValue(
  encoded: string,
  options: LiveControlOption[],
): string | number | boolean | undefined {
  const matched = options.find((opt) => encodeOptionValue(opt.value) === encoded);
  return matched?.value;
}

function formatRangeValue(value: number, unit?: string): string {
  const rounded = Number.isInteger(value) ? String(value) : value.toFixed(1);
  const prefix = value > 0 && unit === "st" ? "+" : "";
  return unit ? `${prefix}${rounded} ${unit}` : `${prefix}${rounded}`;
}

export function LiveControlCard({
  panel,
  interactive,
  busy = false,
  error = "",
  onRefresh,
  onChange,
}: {
  panel: LiveControlPanel;
  interactive: boolean;
  busy?: boolean;
  error?: string;
  onRefresh?: () => void;
  onChange: (nodeId: string, change: Record<string, unknown>) => void;
}) {
  const { language, t } = useLocale();
  const [rangeDrafts, setRangeDrafts] = useState<Record<string, number>>({});
  const title = resolveLocalizedText(panel.title, language) || panel.node_id;
  const subtitle = resolveLocalizedText(panel.subtitle, language);
  const groups = groupControls(panel.controls, language);

  function commitRange(control: LiveControlItem, nextValue: number) {
    setRangeDrafts((current) => {
      const copy = { ...current };
      delete copy[control.id];
      return copy;
    });
    if (nextValue !== Number(control.value)) {
      onChange(panel.node_id, { [control.id]: nextValue });
    }
  }

  return (
    <div className="endpoint-binding live-control-card" data-node-id={panel.node_id}>
      <div className="live-control-header">
        <div className="live-control-title-wrap">
          <SlidersHorizontal size={15} aria-hidden="true" />
          <strong className="live-control-title">{title}</strong>
          <small className="muted live-control-node-id">{panel.node_id}</small>
        </div>
        <div className="live-control-header-right">
          {panel.status.map((badge) => {
            const label = resolveLocalizedText(badge.label, language);
            const text = resolveLocalizedText(badge.text, language);
            return (
              <span
                key={badge.id}
                className={`live-status-pill live-status-${badge.state}`}
                title={text ? `${label}: ${text}` : label}
              >
                <span className="live-status-dot" aria-hidden="true" />
                <span>{label}</span>
                {text && <small>{text}</small>}
              </span>
            );
          })}
          {onRefresh && (
            <button
              type="button"
              className="secondary compact-button live-control-refresh"
              aria-label={t("liveControlsRefresh")}
              title={t("liveControlsRefresh")}
              disabled={busy}
              onClick={onRefresh}
            >
              <RefreshCw size={13} aria-hidden="true" />
            </button>
          )}
        </div>
      </div>

      {subtitle && <small className="muted">{subtitle}</small>}

      {!interactive && (
        <small className="muted live-control-hint" role="status">
          {t("liveControlsStartHint")}
        </small>
      )}

      <div className="live-control-groups">
        {groups.map((group) => (
          <div className="live-control-group" key={group.title || "default"}>
            {group.title && (
              <div className="live-control-group-title">{group.title}</div>
            )}
            <div className="live-control-grid">
              {group.items.map((control) => {
                const label = resolveLocalizedText(control.label, language);
                const hint = resolveLocalizedText(control.hint, language);
                const disabled = !interactive || busy || Boolean(control.disabled);

                if (control.kind === "segmented") {
                  const options = control.options || [];
                  return (
                    <div
                      className="live-control-field live-control-field-wide"
                      key={control.id}
                    >
                      <span className="live-control-label">{label}</span>
                      <div
                        className="live-segmented"
                        role="group"
                        aria-label={label}
                      >
                        {options.map((opt) => {
                          const active = control.value === opt.value;
                          const optLabel = resolveLocalizedText(
                            opt.label,
                            language,
                          );
                          return (
                            <button
                              key={encodeOptionValue(opt.value)}
                              type="button"
                              className={
                                active
                                  ? "live-seg-btn active"
                                  : "secondary live-seg-btn"
                              }
                              aria-pressed={active}
                              disabled={disabled || Boolean(opt.disabled)}
                              onClick={() => {
                                if (!active) {
                                  onChange(panel.node_id, {
                                    [control.id]: opt.value,
                                  });
                                }
                              }}
                            >
                              {optLabel}
                            </button>
                          );
                        })}
                      </div>
                      {hint && <small className="muted">{hint}</small>}
                    </div>
                  );
                }

                if (control.kind === "select") {
                  const options = control.options || [];
                  const encodedCurrent = encodeOptionValue(
                    control.value as string | number | boolean,
                  );
                  const hasCurrent = options.some(
                    (opt) => encodeOptionValue(opt.value) === encodedCurrent,
                  );
                  return (
                    <label className="live-control-field" key={control.id}>
                      <span className="live-control-label">{label}</span>
                      <select
                        aria-label={label}
                        disabled={disabled}
                        value={hasCurrent ? encodedCurrent : ""}
                        onChange={(event) => {
                          const decoded = decodeOptionValue(
                            event.target.value,
                            options,
                          );
                          if (decoded !== undefined) {
                            onChange(panel.node_id, {
                              [control.id]: decoded,
                            });
                          }
                        }}
                      >
                        {!hasCurrent && (
                          <option value="">{String(control.value ?? "")}</option>
                        )}
                        {options.map((opt) => (
                          <option
                            key={encodeOptionValue(opt.value)}
                            value={encodeOptionValue(opt.value)}
                            disabled={Boolean(opt.disabled)}
                          >
                            {resolveLocalizedText(opt.label, language)}
                          </option>
                        ))}
                      </select>
                      {hint && <small className="muted">{hint}</small>}
                    </label>
                  );
                }

                if (control.kind === "toggle") {
                  const active = Boolean(control.value);
                  const danger = control.tone === "danger";
                  return (
                    <div className="live-control-toggle-wrap" key={control.id}>
                      <button
                        type="button"
                        className={[
                          "live-toggle-btn",
                          active ? "active" : "secondary",
                          danger ? "danger" : "",
                        ]
                          .filter(Boolean)
                          .join(" ")}
                        aria-pressed={active}
                        disabled={disabled}
                        onClick={() =>
                          onChange(panel.node_id, { [control.id]: !active })
                        }
                      >
                        <span>{label}</span>
                        <span className="live-toggle-state">
                          {t(active ? "liveControlOn" : "liveControlOff")}
                        </span>
                      </button>
                      {hint && <small className="muted">{hint}</small>}
                    </div>
                  );
                }

                if (control.kind === "range") {
                  const min = control.min ?? 0;
                  const max = control.max ?? 100;
                  const step = control.step ?? 1;
                  const currentValue =
                    rangeDrafts[control.id] ?? Number(control.value ?? min);
                  return (
                    <label className="live-control-field" key={control.id}>
                      <span className="live-control-label-row">
                        <span className="live-control-label">{label}</span>
                        <strong className="live-range-value">
                          {formatRangeValue(currentValue, control.unit)}
                        </strong>
                      </span>
                      <input
                        type="range"
                        aria-label={label}
                        min={min}
                        max={max}
                        step={step}
                        disabled={disabled}
                        value={currentValue}
                        onChange={(event) => {
                          const next = Number(event.target.value);
                          setRangeDrafts((current) => ({
                            ...current,
                            [control.id]: next,
                          }));
                        }}
                        onPointerUp={(event) =>
                          commitRange(
                            control,
                            Number((event.target as HTMLInputElement).value),
                          )
                        }
                        onKeyUp={(event) =>
                          commitRange(
                            control,
                            Number((event.target as HTMLInputElement).value),
                          )
                        }
                        onBlur={(event) =>
                          commitRange(
                            control,
                            Number((event.target as HTMLInputElement).value),
                          )
                        }
                      />
                      {hint && <small className="muted">{hint}</small>}
                    </label>
                  );
                }

                return null;
              })}
            </div>
          </div>
        ))}
      </div>

      {error && (
        <small role="alert" className="error">
          {error}
        </small>
      )}
    </div>
  );
}

export function mergeLiveControlsResponse(
  current: LiveControlsResponse | null,
  incoming: LiveControlsResponse,
): LiveControlsResponse {
  if (
    incoming.runtime_state === "busy" &&
    incoming.panels.length === 0 &&
    current &&
    current.panels.length > 0 &&
    current.graph_id === incoming.graph_id &&
    current.graph_revision === incoming.graph_revision &&
    current.workspace_profile_id === incoming.workspace_profile_id
  ) {
    return {
      ...current,
      session_running: incoming.session_running,
    };
  }
  return incoming;
}

export function ModuleLiveControls({
  metrics,
  running,
}: {
  metrics: Metrics | null;
  running: boolean;
}) {
  const { t } = useLocale();
  const [data, setData] = useState<LiveControlsResponse | null>(null);
  const [busyNodes, setBusyNodes] = useState<Record<string, boolean>>({});
  const [errors, setErrors] = useState<Record<string, string>>({});
  const mounted = useRef(true);

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);

  const refresh = useCallback(async () => {
    try {
      const result: LiveControlsResponse = await api("live-controls");
      if (mounted.current) {
        setData((current) => mergeLiveControlsResponse(current, result));
      }
    } catch {
      // Transient polling errors leave the last rendered state intact.
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [
    refresh,
    metrics?.active_revision,
    metrics?.workspace_profile_id,
    metrics?.endpoint_devices?.state,
    metrics?.devices?.state,
    running,
  ]);

  useEffect(() => {
    const hasPending = Boolean(data?.panels.some((panel) => panel.pending));
    if (!running && !hasPending) return;
    const interval = window.setInterval(
      () => void refresh(),
      hasPending ? 350 : 2500,
    );
    return () => window.clearInterval(interval);
  }, [running, data, refresh]);

  const applyChange = useCallback(
    async (nodeId: string, change: Record<string, unknown>) => {
      setBusyNodes((current) => ({ ...current, [nodeId]: true }));
      setErrors((current) => ({ ...current, [nodeId]: "" }));
      try {
        let lastError: unknown = null;
        for (let attempt = 0; attempt < 4; attempt += 1) {
          try {
            const response = await api(
              `live-controls/${encodeURIComponent(nodeId)}`,
              "POST",
              { change },
            );
            if (mounted.current && response?.panel) {
              setData((current) =>
                current
                  ? {
                      ...current,
                      panels: current.panels.map((item) =>
                        item.node_id === nodeId ? response.panel : item,
                      ),
                    }
                  : current,
              );
            }
            window.setTimeout(() => void refresh(), 120);
            return;
          } catch (error) {
            lastError = error;
            const code = String(error).replace(/^Error: /, "");
            if (code === "live_controls_busy" && attempt < 3) {
              await new Promise((resolve) => window.setTimeout(resolve, 80));
              continue;
            }
            throw error;
          }
        }
        if (lastError) throw lastError;
      } catch (error) {
        if (mounted.current) {
          const code = String(error).replace(/^Error: /, "");
          setErrors((current) => ({
            ...current,
            [nodeId]:
              code === "live_controls_busy"
                ? t("liveControlsBusy")
                : t("liveControlsUpdateFailed"),
          }));
        }
      } finally {
        if (mounted.current) {
          setBusyNodes((current) => ({ ...current, [nodeId]: false }));
        }
      }
    },
    [refresh, t],
  );

  if (!data || data.panels.length === 0) return null;

  const interactive = Boolean(running || data.session_running);

  return (
    <div className="live-controls-section" aria-label={t("liveControlsTitle")}>
      {data.panels.map((panel) => (
        <LiveControlCard
          key={panel.node_id}
          panel={panel}
          interactive={interactive}
          busy={Boolean(busyNodes[panel.node_id])}
          error={errors[panel.node_id] || ""}
          onRefresh={() => void refresh()}
          onChange={(nodeId, change) => void applyChange(nodeId, change)}
        />
      ))}
    </div>
  );
}
