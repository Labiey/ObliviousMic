import { useEffect, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { Play, Square } from "lucide-react";
import { api, upload } from "./api";
import { useLocale } from "./i18n";
import { deviceErrorKey } from "./device-errors";
import { RuntimeFailure } from "./runtime-failure";
import { AudioDeviceOptions } from "./audio-device-options";
import { LiveApplicationAudioSettings } from "./application-audio";
import { ModuleLiveControls } from "./live-controls";
import {
  AudioDeviceRefresh,
  deviceRefreshBlocked,
  parseDeviceSelection,
  type DeviceRefresh,
} from "./audio-device-refresh";
import { reconcileEndpointBindings } from "./endpoint-bindings";
import type { GraphNode } from "./graph";
import type { DeviceSelection, Job, Metrics } from "./types";

export function endpointSessionControls(
  host: { state?: string; cleanup_pending?: boolean },
  jobs: Job[] = [],
  uploading = false,
) {
  const running = host.state === "running";
  const pending = jobs.some(
    (job) =>
      ["queued", "running"].includes(job.state) &&
      ["endpoint_device_start", "endpoint_device_stop"].includes(job.kind),
  );
  const needsStop =
    ["running", "starting", "error"].includes(host.state || "") ||
    Boolean(host.cleanup_pending);
  return {
    running,
    locked: needsStop || host.state === "stopping" || uploading || pending,
    stopDisabled:
      uploading || pending || host.state === "stopping" || !needsStop,
  };
}

type Endpoint = {
  kind: string;
  port: string;
  format?: { sample_rate: number; channels: number };
};
type BindingDirection = "inputs" | "outputs";
type Inventory = {
  graph_id?: string;
  workspace_profile_id?: string | null;
  graph_revision: number;
  file_endpoints?: boolean;
  unsupported_endpoints?: boolean;
  endpoint_types?: Record<string, string>;
  application_sources?: Record<
    string,
    { application?: string; process_id?: number }
  >;
  endpoints?: {
    inputs: Record<string, Endpoint>;
    outputs: Record<string, Endpoint>;
  };
  devices: Record<string, any>[];
  host: Record<string, any>;
};
export function EndpointDevices({
  metrics,
  submit,
  execute,
  jobs = [],
  showAllDevices = false,
  refreshDevices,
  reloadGraph,
  onBindingsSaved,
  sessionActionsTarget,
  children,
}: {
  metrics: Metrics | null;
  submit: (path: string, payload: unknown) => Promise<unknown>;
  execute: (operation: () => Promise<unknown>) => Promise<unknown>;
  jobs?: Job[];
  showAllDevices?: boolean;
  refreshDevices?: () => Promise<DeviceRefresh>;
  reloadGraph?: () => void;
  onBindingsSaved?: () => Promise<unknown>;
  sessionActionsTarget?: HTMLDivElement | null;
  children?: (
    deviceControl: (node: GraphNode, graphId: string) => ReactNode,
  ) => ReactNode;
}) {
  const { t } = useLocale();
  const [inventory, setInventory] = useState<Inventory | null>(null);
  const [bindings, setBindings] = useState<
    Record<string, Record<string, DeviceSelection>>
  >({ inputs: {}, outputs: {} });
  const [texts, setTexts] = useState<Record<string, string>>({});
  const [captions, setCaptions] = useState<Record<string, string>>({});
  const [files, setFiles] = useState<Record<string, File | null>>({});
  const [uploading, setUploading] = useState(false);
  const [savingBindings, setSavingBindings] = useState(false);
  const [bindingsSaved, setBindingsSaved] = useState(false);
  const saving = useRef(false);
  function adoptInventory(result: Inventory) {
    setInventory(result);
    if (result.endpoints)
      setBindings(
        reconcileEndpointBindings(
          result.endpoints,
          result.endpoint_types || {},
          result.host.bindings || { inputs: {}, outputs: {} },
        ),
      );
  }
  useEffect(() => {
    let current = true;
    void execute(async () => {
      const result: Inventory = await api("endpoint-devices");
      if (current && !saving.current) adoptInventory(result);
    });
    return () => {
      current = false;
    };
  }, [
    metrics?.active_revision,
    metrics?.workspace_profile_id,
    metrics?.endpoint_devices?.state,
  ]);
  const host = metrics?.endpoint_devices || inventory?.host || {};
  const { running, locked, stopDisabled } = endpointSessionControls(
    host,
    jobs,
    uploading,
  );
  const bindingsLocked = locked || deviceRefreshBlocked(metrics, jobs);
  const bindingStatus = savingBindings
    ? "savingDeviceBindings"
    : bindingsSaved
      ? "deviceBindingsSaved"
      : "deviceBindingsAutoSave";
  const fileInputs = Object.keys(inventory?.endpoints?.inputs || {}).filter(
    (key) => inventory?.endpoint_types?.[key] === "core.file_source",
  );
  function selectDevice(
    direction: BindingDirection,
    key: string,
    value: DeviceSelection,
  ) {
    if (!inventory || bindingsLocked || saving.current) return;
    const before = bindings;
    const next = {
      ...bindings,
      [direction]: { ...bindings[direction], [key]: value },
    };
    setBindings(next);
    saving.current = true;
    setSavingBindings(true);
    setBindingsSaved(false);
    void execute(async () => {
      let persisted = false;
      try {
        const result = await api("endpoint-devices/routes", "PUT", {
          bindings: next,
          expected_bindings: inventory.host.bindings || {
            inputs: {},
            outputs: {},
          },
          graph_revision: inventory.graph_revision,
        });
        persisted = true;
        setBindings(result.bindings);
        setInventory((current) =>
          current
            ? {
                ...current,
                host: { ...current.host, bindings: result.bindings },
              }
            : current,
        );
        setBindingsSaved(true);
        await onBindingsSaved?.();
      } catch (error) {
        if (!persisted) setBindings(before);
        throw error;
      } finally {
        saving.current = false;
        setSavingBindings(false);
      }
    });
  }
  function deviceSelect(
    direction: BindingDirection,
    key: string,
    applied = true,
  ) {
    const selected = applied ? bindings[direction][key] : null;
    return (
      <select
        aria-label={key + " " + t("deviceRoute")}
        disabled={!applied || bindingsLocked || savingBindings}
        value={selected ?? ""}
        onChange={(event) =>
          selectDevice(direction, key, parseDeviceSelection(event.target.value))
        }
      >
        <option value="">{t(applied ? "systemDefault" : "select")}</option>
        {applied && (
          <AudioDeviceOptions
            devices={inventory?.devices || []}
            direction={direction === "inputs" ? "input" : "output"}
            selected={selected}
            showAll={showAllDevices}
          />
        )}
      </select>
    );
  }
  function nodeDeviceControl(node: GraphNode, graphId: string) {
    const direction =
      node.type === "core.capture"
        ? "inputs"
        : node.type === "core.device_sink"
          ? "outputs"
          : null;
    if (!direction) return null;
    const applied =
      inventory?.graph_id === graphId &&
      inventory.endpoint_types?.[node.id] === node.type &&
      inventory.endpoints?.[direction][node.id]?.kind === "audio";
    return (
      <label className="endpoint-device-binding">
        <span>
          {t(direction === "inputs" ? "inputDevice" : "outputDevice")}
        </span>
        {deviceSelect(direction, node.id, applied)}
        <small className="muted">
          {t(
            !inventory
              ? "loading"
              : !applied
                ? "applyGraphFirst"
                : bindingsLocked
                  ? "deviceRoutesBusy"
                  : bindingStatus,
          )}
        </small>
      </label>
    );
  }
  async function startSession() {
    if (!inventory?.endpoints) return;
    setUploading(true);
    const uploaded: string[] = [];
    let accepted = false;
    try {
      const selected: Record<string, string> = {};
      for (const key of fileInputs) {
        const { file_id } = await upload(files[key]!);
        uploaded.push(file_id);
        selected[key] = file_id;
      }
      const result = await submit("endpoint-devices/start", {
        graph_revision: inventory.graph_revision,
        workspace_profile_id: inventory.workspace_profile_id ?? null,
        files: selected,
      });
      accepted = true;
      return result;
    } finally {
      if (!accepted)
        await Promise.allSettled(
          uploaded.map((id) => api(`uploads/${id}`, "DELETE")),
        );
      setUploading(false);
    }
  }
  const inlineActions = sessionActionsTarget === undefined;
  const actionIconSize = inlineActions ? 15 : 16;
  const sessionActions = inventory?.endpoints && (
    <div className={inlineActions ? "detail-actions" : "graph-run-actions"}>
      <button
        className={inlineActions ? undefined : "compact-button"}
        disabled={
          locked ||
          savingBindings ||
          inventory.unsupported_endpoints ||
          fileInputs.some((key) => !files[key])
        }
        onClick={() => void execute(startSession)}
      >
        <Play size={actionIconSize} aria-hidden="true" />
        {t("startNamedDevices")}
      </button>
      <button
        className={inlineActions ? "secondary" : "secondary compact-button"}
        disabled={stopDisabled}
        onClick={() =>
          void execute(async () => {
            setCaptions({});
            return submit("endpoint-devices/stop", {});
          })
        }
      >
        <Square size={actionIconSize} aria-hidden="true" />
        {t("stop")}
      </button>
    </div>
  );
  const panel = (
    <section className="panel">
      <div className="panel-top">
        <strong>{t("namedDevices")}</strong>
        <span>
          {t(host.state === "error" ? "jobFailed" : host.state || "stopped")}
        </span>
      </div>
      <div className="endpoint-device-body">
        <p>{t("namedDevicesHint")}</p>
        <AudioDeviceRefresh
          disabled={bindingsLocked || savingBindings}
          reloadGraph={reloadGraph}
          refresh={
            refreshDevices
              ? () =>
                  execute(async () => {
                    await refreshDevices();
                    const result: Inventory = await api("endpoint-devices");
                    if (!saving.current) adoptInventory(result);
                  })
              : undefined
          }
        />
        {!inventory?.endpoints ? (
          <p>{t("applyGraphFirst")}</p>
        ) : (
          <>
            <p role="status" className="muted">
              {t(bindingStatus)}
            </p>
            {inventory.unsupported_endpoints && (
              <p>{t("fileEndpointsOffline")}</p>
            )}
            {fileInputs.length > 0 && <p>{t("namedFilesHint")}</p>}
            {(["inputs", "outputs"] as const).map((direction) =>
              Object.entries(inventory.endpoints![direction]).map(
                ([key, endpoint]) =>
                  fileInputs.includes(key) ? (
                    <label className="endpoint-binding" key={key}>
                      <span>
                        {key} · {t("fileInputEndpoint")}
                      </span>
                      <input
                        type="file"
                        accept=".wav,.flac"
                        disabled={locked || savingBindings}
                        aria-label={key + " " + t("fileInputEndpoint")}
                        onChange={(event) =>
                          setFiles({
                            ...files,
                            [key]: event.target.files?.[0] || null,
                          })
                        }
                      />
                      {host.files?.[key] && (
                        <small>
                          {host.files[key].processed_frames} /{" "}
                          {host.files[key].total_frames} frames ·{" "}
                          {t(
                            host.files[key].state === "ended"
                              ? "fileSourceEnded"
                              : host.files[key].state === "feeding"
                                ? "jobRunning"
                                : "stopped",
                          )}
                        </small>
                      )}
                    </label>
                  ) : inventory.endpoint_types?.[key] === "core.soundboard" ? (
                    <div className="endpoint-binding" key={key}>
                      <span>
                        {key} · {t("soundboardTitle")}
                      </span>
                      <small>{t("soundboardReadyHint")} · 48 kHz · 2 ch</small>
                      {host.soundboards?.[key]?.error && (
                        <small role="alert">
                          {t(
                            deviceErrorKey(host.soundboards[key].error) ||
                              "soundboardAudioUnavailable",
                          )}
                        </small>
                      )}
                    </div>
                  ) : inventory.endpoint_types?.[key] === "core.app_capture" ? (
                    <div className="endpoint-binding" key={key}>
                      <span>
                        {key} · {t("applicationAudioEndpoint")}
                      </span>
                      {running &&
                      host.applications?.[key] &&
                      inventory.graph_id ? (
                        <LiveApplicationAudioSettings
                          endpoint={key}
                          graphId={inventory.graph_id}
                          status={host.applications[key]}
                        />
                      ) : (
                        <strong>
                          {inventory.application_sources?.[key]?.application ||
                            t("applicationAudioChoose")}
                        </strong>
                      )}
                      <small>
                        48 kHz · 2 ch
                        {!running && " · " + t("applicationAudioRouteHint")}
                      </small>
                    </div>
                  ) : endpoint.kind === "audio" ? (
                    <label className="endpoint-device-binding" key={key}>
                      <span>
                        {key} ·{" "}
                        {t(
                          direction === "inputs"
                            ? "captureEndpoint"
                            : "playbackEndpoint",
                        )}
                        <small>
                          {endpoint.format?.sample_rate} Hz ·{" "}
                          {endpoint.format?.channels} ch
                        </small>
                      </span>
                      {deviceSelect(direction, key)}
                      {direction === "outputs" && host.outputs?.[key] && (
                        <small>
                          {t("outputQueue")}: {host.outputs[key].queued_frames}{" "}
                          / {host.outputs[key].capacity_frames} frames
                          {host.outputs[key].buffered
                            ? " · " + t("bufferedPlayback")
                            : ""}
                          {host.outputs[key].finished
                            ? " · " + t("playbackFinished")
                            : ""}
                        </small>
                      )}
                    </label>
                  ) : direction === "inputs" && endpoint.port === "text" ? (
                    <div className="endpoint-binding" key={key}>
                      <label>
                        {key}
                        <textarea
                          aria-label={key + " " + t("textInputEndpoint")}
                          maxLength={16384}
                          disabled={host.closed_text_inputs?.includes(key)}
                          value={texts[key] || ""}
                          onChange={(event) =>
                            setTexts({ ...texts, [key]: event.target.value })
                          }
                        />
                      </label>
                      <button
                        className="secondary"
                        disabled={
                          !running ||
                          !texts[key]?.trim() ||
                          host.closed_text_inputs?.includes(key)
                        }
                        onClick={() =>
                          void execute(() =>
                            api(`endpoint-devices/text/${key}`, "POST", {
                              text: texts[key],
                            }),
                          )
                        }
                      >
                        {t("sendText")}
                      </button>
                      <button
                        className="secondary"
                        disabled={
                          !running || host.closed_text_inputs?.includes(key)
                        }
                        onClick={() =>
                          void execute(() =>
                            api(`endpoint-devices/text/${key}/end`, "POST"),
                          )
                        }
                      >
                        {t("endTextInput")}
                      </button>
                      <small>
                        {t(
                          host.closed_text_inputs?.includes(key)
                            ? "textInputEnded"
                            : "endTextInputHint",
                        )}
                      </small>
                      <TextOverlayControl
                        endpoint={key}
                        status={host.text_overlays?.[key]}
                        running={running}
                        execute={execute}
                      />
                    </div>
                  ) : direction === "outputs" ? (
                    <div className="endpoint-binding" key={key}>
                      <span>
                        {key} · {t("textOutputEndpoint")}
                      </span>
                      <button
                        className="secondary"
                        disabled={!running}
                        onClick={() =>
                          void execute(async () => {
                            const result = await api(
                              `endpoint-devices/read/${key}`,
                              "POST",
                            );
                            setCaptions({
                              ...captions,
                              [key]: result.packets
                                .map((packet: any) => packet.value.text || "")
                                .join("\n"),
                            });
                          })
                        }
                      >
                        {t("readCaptions")}
                      </button>
                      <TextOverlayControl
                        endpoint={key}
                        status={host.text_overlays?.[key]}
                        running={running}
                        execute={execute}
                      />
                      {captions[key] && (
                        <pre className="caption-result">{captions[key]}</pre>
                      )}
                    </div>
                  ) : null,
              ),
            )}
            <ModuleLiveControls metrics={metrics} running={running} />
          </>
        )}
        {inlineActions
          ? sessionActions
          : sessionActionsTarget &&
            createPortal(sessionActions, sessionActionsTarget)}
        {host.error && (
          <p className="error">
            <RuntimeFailure failure={host.failure} error={host.error} />
            {host.open_diagnostics?.endpoint &&
              (!host.failure || host.failure.phase === "device_open") && (
                <small>
                  {" · "}
                  {t("devicePhase_" + host.open_diagnostics.stage)}
                  {" · "}
                  {!host.failure?.endpoint && host.open_diagnostics.endpoint}
                  {host.open_diagnostics.portaudio_code != null
                    ? ` · PortAudio ${host.open_diagnostics.portaudio_code}`
                    : ""}
                </small>
              )}
          </p>
        )}
      </div>
    </section>
  );
  return (
    <>
      {panel}
      {children?.(nodeDeviceControl)}
    </>
  );
}

function TextOverlayControl({
  endpoint,
  status,
  running,
  execute,
}: {
  endpoint: string;
  status?: Record<string, unknown>;
  running: boolean;
  execute: (operation: () => Promise<unknown>) => Promise<unknown>;
}) {
  const { t } = useLocale();
  if (!status) return null;
  return (
    <button
      className="secondary"
      disabled={
        !running || status.state === "closed" || status.state === "error"
      }
      onClick={() =>
        void execute(() =>
          api(`endpoint-devices/overlays/${endpoint}`, "POST", {
            action: "toggle",
          }),
        )
      }
    >
      {t(status.visible ? "hideTextOverlay" : "showTextOverlay")}
    </button>
  );
}
