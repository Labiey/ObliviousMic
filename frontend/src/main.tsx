import { moduleLabel } from "./catalog-presentation";
import { latestModuleVersions } from "./catalog-state";
import {
  deviceRefreshBlocked,
  type DeviceRefresh,
} from "./audio-device-refresh";
import { SoundboardSettings } from "./soundboard";
import React, {
  useState,
  useRef,
  useEffect,
  useCallback,
  useMemo,
} from "react";
import { createRoot } from "react-dom/client";
import {
  Workflow,
  Package,
  Settings2,
  Home as HomeIcon,
  FileAudio,
  ClipboardList,
  Languages,
  ChevronRight,
  ChevronDown,
  Check,
  Play,
  Download,
  Upload,
  Undo2,
  Redo2,
  Settings,
  UserRound,
  Bookmark,
} from "lucide-react";
import "@xyflow/react/dist/style.css";
import "./style.css";
import { api, upload, setWorkspaceScope } from "./api";
import {
  seed,
  defaults,
  hotChange,
  type Graph,
  type Module,
  type GraphNode,
} from "./graph";
import { freshNodeId } from "./ports";
import { GraphHistory } from "./history";
import { I18nProvider, useLocale } from "./i18n";
import { deviceErrorKey } from "./device-errors";
import { languageCatalogs } from "./translations";
import { GraphEditor } from "./graph-editor";
import { EndpointOffline } from "./endpoint-offline";
import { EndpointDevices } from "./endpoint-devices";
import { NodeEndpointParameters, NodeParameters } from "./node-parameters";
import { Home, RuntimeMonitor } from "./home";
import { ModuleSettings } from "./module-settings";
import { liveParameterBlockReason } from "./live-parameters";
import { LiveAudioWorkbench } from "./live-audio-workbench";
import {
  rebaseGraphParameters,
  rebaseParameterValues,
  type WorkbenchSave,
  type WorkbenchSaved,
} from "./workbench-parameters";
import { GraphManagement } from "./graph-management";
import {
  GraphState,
  hasUnsavedGraphChanges,
  hasProcessingGraphChanges,
} from "./graph-status";
import {
  ServiceConnection,
  GraphReadyLight,
  graphReadyForStart,
} from "./connection-status";
import {
  NodeVersionNotice,
  nodeVersionMatches,
  upgradeNodePreset,
  upgradeNodeVersion,
} from "./node-version";
import {
  presetValues,
  editedPreset,
  presetErrorKey,
  type ParameterPreset,
  type PresetBinding,
} from "./parameter-presets";
import { linkedPresetEdits, synchronizePreset } from "./linked-parameters";
import { ModuleLibrary } from "./module-library";
import { useOfficialModuleCatalog } from "./use-official-module-catalog";
import { withoutModule } from "./module-removal";
import { SettingsPage, LanguagePage } from "./settings";
import { ThemeProvider, useTheme, loadSelectedTheme } from "./themes";
import { BrandMark } from "./brand-mark";
import { ThemeEasterEgg } from "./theme-easter-egg";
import { Jobs, effectiveJobState, endpointSessionJobs } from "./jobs";
import { NotificationStack, type Notification } from "./notifications";
import { reconcileConfiguration } from "./configuration-sync";
import { moduleErrorKey } from "./module-errors";
import { StatusConnection } from "./status-connection";

import type {
  Workspace,
  Profile,
  WorkspaceSummary,
  Asset,
  Job,
  Metrics,
  Routes,
  SystemInfo,
  GraphStatus,
} from "./types";
const routeDefaults: Routes = {
  input_device: null,
  output_device: null,
  sample_rate: 16000,
  output_sample_rate: 16000,
  channels: 1,
  output_channels: 1,
};
function App() {
  const theme = useTheme();
  const locale = useLocale(),
    { language, t } = locale;
  const [authenticated, setAuthenticated] = useState(false),
    [token, setToken] = useState(""),
    [loginError, setLoginError] = useState("");
  const [serviceConnected, setServiceConnected] = useState(false);
  const [tab, setTab] = useState("home"),
    [moduleId, setModuleId] = useState(""),
    [expanded, setExpanded] = useState(false);
  const [libraryExpanded, setLibraryExpanded] = useState(false),
    [libraryPage, setLibraryPage] = useState<"installed" | "install">(
      "installed",
    );
  const [notifications, setNotifications] = useState<Notification[]>([]);
  const notificationId = useRef(0);
  const seenMergeWarnings = useRef(new Set<string>());
  const notify = useCallback(
    (
      kind: Notification["kind"],
      message: string,
      persistent = kind === "error",
      detail?: string,
      at?: string,
    ) => {
      const item = {
        id: ++notificationId.current,
        kind,
        message,
        persistent,
        detail,
        at,
      };
      setNotifications((current) =>
        persistent &&
        current.some(
          (n) =>
            n.kind === kind && n.message === message && n.detail === detail,
        )
          ? current
          : [...current, item],
      );
    },
    [],
  );
  const dismissNotification = useCallback((id: number) => {
    setNotifications((current) => current.filter((n) => n.id !== id));
  }, []);
  const [busy, setBusy] = useState(false),
    [dirty, setDirty] = useState(false);
  const [workspace, setWorkspace] = useState<Workspace | null>(null),
    [modules, setModules] = useState<Module[]>([]),
    [packages, setPackages] = useState<Record<string, any>[]>([]);
  const catalog = useOfficialModuleCatalog(
    authenticated &&
      locale.confirmed &&
      (tab === "graph" || (tab === "library" && libraryPage === "installed")),
  );
  const latestVersions = useMemo(
    () => latestModuleVersions(modules, packages, catalog.entries),
    [modules, packages, catalog.entries],
  );
  const [graphStatus, setGraphStatus] = useState<GraphStatus | null>(null);
  const [profiles, setProfiles] = useState<Profile[]>([]),
    [assets, setAssets] = useState<Asset[]>([]),
    [jobs, setJobs] = useState<Job[]>([]);
  const [workspaceProfiles, setWorkspaceProfiles] = useState<
    WorkspaceSummary[]
  >([]);
  const [graph, setGraph] = useState<Graph>(structuredClone(seed)),
    [selected, setSelected] = useState<string | null>("loudness");
  const [sessionActionsTarget, setSessionActionsTarget] =
    useState<HTMLDivElement | null>(null);
  const [quickParametersTarget, setQuickParametersTarget] =
    useState<HTMLDivElement | null>(null);
  const [compiled, setCompiled] = useState<Record<string, any> | null>(null),
    [policy, setPolicy] = useState("warm");
  const [routes, setRoutes] = useState<Routes>(routeDefaults),
    [devices, setDevices] = useState<Record<string, any>[]>([]),
    [metrics, setMetrics] = useState<Metrics | null>(null),
    [system, setSystem] = useState<SystemInfo | null>(null);
  const historyRef = useRef(new GraphHistory(seed));
  const presetRecords = useRef<Record<string, ParameterPreset>>({});
  const presetEdits = useRef<Record<string, ParameterPreset>>({});
  const presetOperations = useRef(new Set<Promise<unknown>>());
  const [moduleSelection, setModuleSelection] = useState<
    Record<string, string>
  >({});
  const [, invalidatePresets] = useState(0);
  const submittedGraphJob = useRef<{
    id: string;
    workspace: string | null;
  } | null>(null);
  const submittedEndpointJobs = useRef(new Set<string>());
  const workspaceRef = useRef(workspace),
    routesRef = useRef(routes),
    dirtyRef = useRef(dirty),
    scopeReady = useRef(false);
  workspaceRef.current = workspace;
  routesRef.current = routes;
  dirtyRef.current = dirty;
  const reportError = useCallback(
    (message: string, duringLogin = false) => {
      const denied = message.includes("authentication_required");
      if (denied) setAuthenticated(false);
      if (duringLogin || denied) setLoginError(message);
      else notify("error", message);
    },
    [notify],
  );
  const safe = useCallback(
    async (fn: () => Promise<any>) => {
      try {
        return await fn();
      } catch (e) {
        reportError(String(e));
        return null;
      }
    },
    [reportError],
  );
  const refreshInventory = useCallback(async () => {
    await Promise.all([
      api("modules").then((value) => {
        setModules(value.modules);
        setPackages(value.installed_packages);
      }),
      api("voices").then((value) => setProfiles(value.voices)),
      api("assets").then((value) => setAssets(value.assets)),
    ]);
  }, []);
  const jobInventoryVersion = useRef<string | null>(null);
  const refreshJobs = useCallback(async () => {
    const j: { jobs: Job[] } = await api("jobs");
    setJobs(j.jobs);
    for (const job of j.jobs) {
      if (
        !submittedEndpointJobs.current.has(job.job_id) ||
        job.finished_at === null
      )
        continue;
      const session = endpointSessionJobs.get(job.kind);
      const state = effectiveJobState(job);
      if (
        !session ||
        (state !== "completed" && state !== "failed" && state !== "cancelled")
      )
        continue;
      submittedEndpointJobs.current.delete(job.job_id);
      if (state === "failed") {
        const detail = job.error_code || job.result?.error;
        notify(
          "error",
          session.failed,
          true,
          typeof detail === "string" ? detail : undefined,
        );
      } else notify("notice", session[state]);
    }
    const version = j.jobs
      .filter(
        (job) =>
          job.finished_at &&
          [
            "package_install",
            "module_install",
            "module_update_all",
            "asset_import",
            "module_resources",
            "module_resource_import",
            "initialize",
            "enroll",
            "bake",
            "validate_artifact",
          ].includes(job.kind),
      )
      .map((job) => job.job_id)
      .join(",");
    if (
      jobInventoryVersion.current !== null &&
      version !== jobInventoryVersion.current
    )
      void safe(refreshInventory);
    jobInventoryVersion.current = version;
    const tracked = submittedGraphJob.current;
    const result =
      tracked && j.jobs.find((job: Job) => job.job_id === tracked.id);
    if (
      result &&
      tracked?.workspace === (workspaceRef.current?.active_profile_id ?? null)
    ) {
      const state = effectiveJobState(result);
      if (state === "failed") {
        notify(
          "error",
          result.error_code ||
            result.result?.error_code ||
            "graph_apply_failed",
        );
        submittedGraphJob.current = null;
      } else if (
        state === "completed" &&
        result.result?.state === "COMMITTED"
      ) {
        notify("notice", "graphApplied");
        submittedGraphJob.current = null;
      }
    }
  }, [notify, refreshInventory, safe]);
  const refreshGraphs = useCallback(async () => {
    await Promise.all([
      api("processing-graphs").then((value) =>
        setWorkspaceProfiles(value.graphs),
      ),
      api("processing-graphs/status").then(setGraphStatus),
    ]);
  }, []);
  const refresh = useCallback(async () => {
    await Promise.all([refreshJobs(), refreshGraphs(), refreshInventory()]);
  }, [refreshGraphs, refreshInventory, refreshJobs]);
  useEffect(() => {
    if (
      authenticated &&
      locale.confirmed &&
      ["graph", "library", "module", "offline"].includes(tab)
    )
      void safe(refreshInventory);
  }, [authenticated, locale.confirmed, tab, refreshInventory, safe]);
  const change = useCallback((next: Graph, record = true) => {
    if (historyRef.current.update(next, record)) {
      setGraph(historyRef.current.present);
      setDirty(true);
      dirtyRef.current = true;
      setCompiled(null);
    }
  }, []);
  const commitDrag = useCallback((before: Graph) => {
    historyRef.current.commitPreview(before);
    setGraph({ ...historyRef.current.present });
  }, []);
  const moveHistory = useCallback((redo = false) => {
    const h = historyRef.current;
    if (redo ? h.redo() : h.undo()) {
      restoreLinkedHistory();
      setGraph(h.present);
      setDirty(true);
      setCompiled(null);
    }
  }, []);
  useEffect(() => {
    const keys = (e: KeyboardEvent) => {
      if (
        tab !== "graph" ||
        document.querySelector("dialog[open]") ||
        (e.target as HTMLElement)?.closest(
          "input,textarea,select,[contenteditable=true]",
        )
      )
        return;
      if (
        (e.ctrlKey || e.metaKey) &&
        ["z", "y"].includes(e.key.toLowerCase())
      ) {
        e.preventDefault();
        moveHistory(e.shiftKey || e.key.toLowerCase() === "y");
      }
    };
    window.addEventListener("keydown", keys);
    return () => window.removeEventListener("keydown", keys);
  }, [tab, moveHistory]);
  useEffect(() => {
    const listener = (e: Event) => notify("error", (e as CustomEvent).detail);
    window.addEventListener("obmic-error", listener);
    return () => window.removeEventListener("obmic-error", listener);
  }, [notify]);
  useEffect(() => {
    async function login(value: string) {
      const response = await fetch("/api/session", {
        method: "POST",
        credentials: "same-origin",
        headers: value ? { Authorization: "Bearer " + value } : {},
      });
      if (!response.ok) throw new Error("authentication_required");
      setAuthenticated(true);
      setToken("");
      setLoginError("");
      history.replaceState(null, "", location.pathname);
    }
    const connect = () =>
      void login(
        new URLSearchParams(location.hash.slice(1)).get("token") || "",
      ).catch((error) => reportError(String(error), true));
    connect();
    window.addEventListener("hashchange", connect);
    return () => window.removeEventListener("hashchange", connect);
  }, [reportError]);
  async function manualLogin() {
    const response = await fetch("/api/session", {
      method: "POST",
      credentials: "same-origin",
      headers: { Authorization: "Bearer " + token },
    });
    if (!response.ok) throw new Error("authentication_required");
    setAuthenticated(true);
    setToken("");
    setLoginError("");
  }
  async function adopt(value: Workspace, keepTableDrafts = false) {
    workspaceRef.current = value;
    setWorkspace(value);
    setWorkspaceScope(value.active_profile_id);
    scopeReady.current = true;
    historyRef.current.setLimit(value.preferences.undo_limit);
    if (!keepTableDrafts) {
      presetRecords.current = {};
      presetEdits.current = {};
    }
    for (const record of value.linked_presets || []) {
      if (!presetEdits.current[record.preset_id])
        presetRecords.current[record.preset_id] = record;
    }
    let preview = value.configuration.graph;
    const edits = linkedPresetEdits(preview, presetEdits.current);
    for (const edit of edits) {
      if (edit.compatible && edit.settings)
        preview = synchronizePreset(preview, edit);
    }
    historyRef.current.reset(preview);
    setGraph(historyRef.current.present);
    setRoutes(value.configuration.routes);
    routesRef.current = value.configuration.routes;
    setDirty(edits.length > 0);
    dirtyRef.current = edits.length > 0;
    setSelected(
      value.configuration.graph.nodes.find(
        (n) => !["core.source", "core.sink"].includes(n.type),
      )?.id || null,
    );
    setCompiled(null);
    setNotifications((current) =>
      current.filter(
        (n) => n.kind !== "error" && n.message !== "workspace_changed",
      ),
    );
    const d = await api("devices");
    setDevices(d.devices);
  }
  async function reloadGraph() {
    const workspace = workspaceRef.current;
    const unsaved =
      dirtyRef.current ||
      Object.keys(presetEdits.current).length > 0 ||
      (workspace &&
        JSON.stringify(routesRef.current) !==
          JSON.stringify(workspace.configuration.routes));
    if (busy || (unsaved && !window.confirm(t("reloadGraphConfirm")))) return;
    setBusy(true);
    try {
      await safe(async () => {
        await Promise.all([...presetOperations.current]);
        await adopt(await api("workspace"));
        await refreshGraphs();
      });
    } finally {
      setBusy(false);
    }
  }
  async function refreshAudioDevices(): Promise<DeviceRefresh> {
    const value = workspaceRef.current;
    const result: DeviceRefresh = await api("devices/refresh", "POST");
    if (workspaceRef.current?.active_profile_id !== value?.active_profile_id)
      throw new Error("workspace_changed");
    // Keep the draft's baseline so a later save can detect another tab's edits.
    setDevices(result.devices);
    await refreshGraphs();
    notify("notice", "audioDevicesRefreshed");
    return result;
  }
  useEffect(() => {
    setServiceConnected(false);
    if (!authenticated || !locale.confirmed) return;
    let stopped = false;
    jobInventoryVersion.current = null;
    void safe(refresh);
    safe(async () => {
      const value = await api("workspace");
      await loadSelectedTheme(theme.apply);
      if (stopped) return;
      await adopt(value);
      setSystem(await api("system"));
      if (value.preferences.language !== locale.language)
        await api("preferences", "PUT", { language: locale.language });
    });
    const pendingRefreshes = new Set<string>();
    const refreshErrors = new Map<string, string>();
    let outageNotified = false;
    let workspaceMismatch = false;
    const poll = async (key: string, read: () => Promise<void>) => {
      if (stopped || pendingRefreshes.has(key)) return;
      pendingRefreshes.add(key);
      try {
        await read();
        refreshErrors.delete(key);
      } catch (e) {
        const message = String(e);
        if (!stopped && message !== refreshErrors.get(key)) {
          refreshErrors.set(key, message);
          reportError(message);
        }
      } finally {
        pendingRefreshes.delete(key);
      }
    };
    const refreshSnapshot = () => {
      void poll("jobs", refreshJobs);
      void poll("graphs", refreshGraphs);
    };
    const connection = new StatusConnection(
      `${location.protocol === "https:" ? "wss:" : "ws:"}//${location.host}/ws/v1/events`,
      {
        connected: (reconnected) => {
          if (stopped) return;
          outageNotified = false;
          setServiceConnected(true);
          setNotifications((current) =>
            current.filter(
              (n) =>
                n.message !== "connectionLost" &&
                (n.kind !== "error" ||
                  !/Failed to fetch|NetworkError|Load failed/.test(n.message)),
            ),
          );
          if (reconnected) {
            refreshSnapshot();
            void poll("inventory", refreshInventory);
          }
        },
        disconnected: () => {
          if (stopped || outageNotified) return;
          outageNotified = true;
          setServiceConnected(false);
          setMetrics(null);
          notify("notice", "connectionLost", true);
        },
        rejected: () => {
          if (!stopped) setAuthenticated(false);
        },
        message: (data) => {
          if (stopped) return;
          const event = JSON.parse(data);
          if (
            !["metrics", "audio_levels", "identity_monitor"].includes(
              event.type,
            )
          )
            return;
          const pid = workspaceRef.current?.active_profile_id ?? null;
          if (
            scopeReady.current &&
            (event.data.workspace_profile_id ?? null) !== pid
          ) {
            if (!workspaceMismatch) {
              workspaceMismatch = true;
              notify("notice", "workspace_changed", true);
            }
            return;
          }
          if (workspaceMismatch) {
            workspaceMismatch = false;
            setNotifications((current) =>
              current.filter((n) => n.message !== "workspace_changed"),
            );
          }
          if (event.type === "identity_monitor") {
            window.dispatchEvent(
              new CustomEvent("obmic-identity-monitor", { detail: event.data }),
            );
          } else if (event.type === "audio_levels") {
            window.dispatchEvent(
              new CustomEvent("obmic-audio-levels", { detail: event.data }),
            );
          } else {
            const metrics: Metrics = event.data;
            const warnings = metrics.runtime.merge_warnings ?? [];
            for (const warning of warnings) {
              if (!seenMergeWarnings.current.has(warning.id)) {
                const dropped = warning.code === "merge_overlay_queue_full";
                const location = `${warning.node_id}.${warning.port}`;
                notify(
                  "warning",
                  dropped ? "mergeOverlayDropped" : "mergeInputLate",
                  false,
                  dropped && typeof warning.dropped_ms === "number"
                    ? `${location} · ${warning.dropped_ms} ms`
                    : location,
                  warning.at,
                );
              }
            }
            seenMergeWarnings.current = new Set(warnings.map(({ id }) => id));
            setMetrics(metrics);
          }
        },
      },
    );
    const resume = () => connection.resume();
    const visible = () => {
      if (document.visibilityState === "visible") resume();
    };
    connection.start();
    window.addEventListener("online", resume);
    window.addEventListener("pageshow", resume);
    document.addEventListener("visibilitychange", visible);
    const timer = setInterval(() => void refreshSnapshot(), 2000);
    return () => {
      stopped = true;
      clearInterval(timer);
      window.removeEventListener("online", resume);
      window.removeEventListener("pageshow", resume);
      document.removeEventListener("visibilitychange", visible);
      connection.stop();
    };
  }, [
    authenticated,
    locale.confirmed,
    notify,
    refresh,
    refreshGraphs,
    refreshInventory,
    refreshJobs,
    reportError,
    safe,
  ]);
  async function synchronizeConfiguration() {
    const before = workspaceRef.current;
    if (!before) throw new Error("workspace_not_loaded");
    const remote: Workspace = await api("workspace");
    if (
      workspaceRef.current?.active_profile_id !== before.active_profile_id ||
      remote.active_profile_id !== before.active_profile_id
    )
      throw new Error("workspace_changed");
    // A save may finish while this GET is in flight. Compare with the latest
    // accepted baseline rather than restoring the earlier revision.
    const current = workspaceRef.current!;
    if (remote.configuration.revision < current.configuration.revision)
      return current;
    const nextRoutes = reconcileConfiguration(
      current.configuration,
      remote.configuration,
      routesRef.current,
    );
    routesRef.current = nextRoutes;
    setRoutes(nextRoutes);
    const updated = { ...current, configuration: remote.configuration };
    workspaceRef.current = updated;
    setWorkspace(updated);
    return updated;
  }
  async function deviceBindingsSaved() {
    await synchronizeConfiguration();
    await refreshGraphs();
  }
  function hasLinkedTableEdits(graph: Graph) {
    return linkedPresetEdits(graph, presetEdits.current).length > 0;
  }
  async function saveConfiguration() {
    await Promise.all([...presetOperations.current]);
    const value = await synchronizeConfiguration();
    const submitted = {
      graph: structuredClone(historyRef.current.present),
      routes: structuredClone(routesRef.current),
    };
    const edits = structuredClone(
      linkedPresetEdits(submitted.graph, presetEdits.current),
    );
    const result = await api("workspace/configuration", "PUT", {
      change: submitted,
      expected_revision: value.configuration.revision,
      preset_updates: edits.map((p) => ({
        module_id: p.module_id,
        preset_id: p.preset_id,
        version: p.module_version,
        expected_revision: p.revision,
        settings: p.settings,
      })),
    });
    if (workspaceRef.current?.active_profile_id !== value.active_profile_id)
      throw new Error("workspace_changed");
    const updated = { ...value, configuration: result };
    workspaceRef.current = updated;
    setWorkspace(updated);
    for (const preset of edits) {
      const current = presetEdits.current[preset.preset_id];
      const saved = { ...preset, revision: preset.revision + 1 };
      presetRecords.current[preset.preset_id] = saved;
      if (JSON.stringify(current?.settings) === JSON.stringify(preset.settings))
        delete presetEdits.current[preset.preset_id];
      else if (current)
        presetEdits.current[preset.preset_id] = {
          ...current,
          revision: saved.revision,
        };
    }
    const changed =
      hasLinkedTableEdits(historyRef.current.present) ||
      JSON.stringify(submitted) !==
        JSON.stringify({
          graph: historyRef.current.present,
          routes: routesRef.current,
        });
    setDirty(changed);
    dirtyRef.current = changed;
    notify("notice", "draftSaved");
    return result;
  }
  async function saveRoutes() {
    const value = await synchronizeConfiguration();
    const submitted = routesRef.current;
    const report = await api("devices/routes", "PUT", submitted);
    const current = workspaceRef.current;
    if (current?.active_profile_id !== value.active_profile_id)
      throw new Error("workspace_changed");
    if (report.configuration.revision >= current.configuration.revision) {
      const routes = reconcileConfiguration(
        current.configuration,
        report.configuration,
        routesRef.current === submitted ? report.routes : routesRef.current,
      );
      const updated = { ...current, configuration: report.configuration };
      workspaceRef.current = updated;
      setWorkspace(updated);
      setRoutes(routes);
      routesRef.current = routes;
    }
    notify("notice", "routesSaved");
  }
  async function saveFull() {
    return saveConfiguration();
  }
  async function saveCurrentConfiguration() {
    setBusy(true);
    try {
      await saveFull();
    } finally {
      setBusy(false);
    }
  }
  async function switchProfile(pid: string | null) {
    setBusy(true);
    try {
      await Promise.all([...presetOperations.current]);
      if (
        dirtyRef.current ||
        JSON.stringify(routesRef.current) !==
          JSON.stringify(workspaceRef.current?.configuration.routes)
      )
        await saveFull();
      const result = await api("workspace/activate", "POST", {
        profile_id: pid,
      });
      await adopt(result, true);
      setMetrics(null);
      notify("notice", "profileSaved");
    } finally {
      setBusy(false);
    }
  }
  async function createProfile(name: string) {
    const profile = await api("processing-graphs", "POST", { name });
    await switchProfile(profile.profile_id);
    await refreshGraphs();
  }
  async function saveTable(id: string, version?: string) {
    const base = presetEdits.current[id] || presetRecords.current[id];
    if (!base) throw new Error("preset_link_unavailable");
    const record = { ...base, module_version: version || base.module_version };
    const result = await api(
      `modules/${record.module_id}/presets/${id}`,
      "PATCH",
      {
        expected_revision: record.revision,
        version: record.module_version,
        change: { settings: record.settings },
      },
    );
    const saved = { ...record, revision: result.revision };
    presetRecords.current[id] = saved;
    if (
      JSON.stringify(presetEdits.current[id]?.settings) ===
      JSON.stringify(record.settings)
    )
      delete presetEdits.current[id];
    else if (presetEdits.current[id])
      presetEdits.current[id].revision = result.revision;
    invalidatePresets((v) => v + 1);
    return saved;
  }
  async function validateAndApply() {
    setBusy(true);
    try {
      await Promise.all([...presetOperations.current]);
      const current = await synchronizeConfiguration();
      const runtime: Metrics = await api("metrics");
      if ((runtime.workspace_profile_id ?? null) !== current.active_profile_id)
        throw new Error("workspace_changed");
      const submitted = structuredClone({
        graph: historyRef.current.present,
        routes: routesRef.current,
      });
      const edits = structuredClone(
        linkedPresetEdits(submitted.graph, presetEdits.current),
      );
      const report = await api("processing-graphs/save-apply", "POST", {
        change: submitted,
        expected_revision: current.configuration.revision,
        runtime_revision: runtime.active_revision,
        policy,
        preset_updates: edits.map((p) => ({
          module_id: p.module_id,
          preset_id: p.preset_id,
          settings: p.settings,
          version: p.module_version,
          expected_revision: p.revision,
        })),
      });
      if (workspaceRef.current?.active_profile_id !== current.active_profile_id)
        throw new Error("workspace_changed");
      const updated = { ...current, configuration: report.configuration };
      workspaceRef.current = updated;
      setWorkspace(updated);
      const graphChanged =
        JSON.stringify(historyRef.current.present) !==
        JSON.stringify(submitted.graph);
      if (!graphChanged) {
        historyRef.current.update(report.configuration.graph, false);
        setGraph(historyRef.current.present);
      }
      for (const record of edits) {
        presetRecords.current[record.preset_id] = {
          ...record,
          revision: record.revision + 1,
        };
        const pending = presetEdits.current[record.preset_id];
        if (
          JSON.stringify(pending?.settings) === JSON.stringify(record.settings)
        )
          delete presetEdits.current[record.preset_id];
        else if (pending) pending.revision = record.revision + 1;
      }
      const changed =
        graphChanged ||
        hasLinkedTableEdits(historyRef.current.present) ||
        JSON.stringify(routesRef.current) !== JSON.stringify(submitted.routes);
      setDirty(changed);
      dirtyRef.current = changed;
      submittedGraphJob.current = {
        id: report.job.job_id,
        workspace: current.active_profile_id,
      };
      setJobs((jobs) => [report.job, ...jobs]);
      notify("notice", "submitted");
    } finally {
      setBusy(false);
    }
  }
  async function run(path: string, payload: any) {
    const job: Job = await api(path, "POST", payload);
    if (job.kind === "graph_transaction")
      submittedGraphJob.current = {
        id: job.job_id,
        workspace: workspaceRef.current?.active_profile_id ?? null,
      };
    const session = endpointSessionJobs.get(job.kind);
    if (session) {
      submittedEndpointJobs.current.add(job.job_id);
      setNotifications((current) =>
        current.filter((item) => item.message !== session.failed),
      );
    }
    setJobs((current) => [
      job,
      ...current.filter((v) => v.job_id !== job.job_id),
    ]);
    notify("notice", "submitted");
    return job;
  }
  const current = graph.nodes.find((n) => n.id === selected),
    mod = modules.find((m) => m.manifest.module_id === current?.type),
    detailed = modules.find((m) => m.manifest.module_id === moduleId);
  async function upgradeSelectedNode() {
    if (!current || !mod) return;
    setBusy(true);
    try {
      await Promise.all([...presetOperations.current]);
      const id = bindingFor(current.id, current.type).id;
      if (!id) throw new Error("preset_link_unavailable");
      const effective = await upgradeNodePreset(
        current,
        mod,
        presetEdits.current[id] || presetRecords.current[id],
        presetEdits.current[id],
      );
      // The edited values now belong to the new table. Do not also submit them
      // against the old schema or propagate them into still-pinned nodes.
      let next = historyRef.current.present;
      if (presetEdits.current[id]) {
        const original = presetRecords.current[id];
        if (original?.compatible) next = synchronizePreset(next, original);
        delete presetEdits.current[id];
      }
      presetRecords.current[effective.preset_id] = effective;
      change(
        upgradeNodeVersion(
          next,
          current.id,
          mod,
          effective.settings || {},
          effective.preset_id,
        ),
      );
      notify("notice", "nodeVersionUpdated");
    } finally {
      setBusy(false);
    }
  }
  function changeNode(
    id: string,
    values: Record<string, unknown>,
    version?: string,
  ) {
    const node = historyRef.current.present.nodes.find((n) => n.id === id);
    if (node?.preset_id) editPreset(node.preset_id, values, version);
    change({
      ...historyRef.current.present,
      nodes: historyRef.current.present.nodes.map((n) =>
        n.id === id ? { ...n, settings: values } : n,
      ),
    });
  }
  function editPreset(
    id: string,
    values: Record<string, unknown>,
    version?: string,
  ) {
    const record = presetEdits.current[id] || presetRecords.current[id];
    if (!record) throw new Error("preset_link_unavailable");
    const edited = editedPreset(record, values, version);
    presetEdits.current[id] = edited;
    synchronize(edited);
    invalidatePresets((v) => v + 1);
    if (hasLinkedTableEdits(historyRef.current.present)) {
      setDirty(true);
      dirtyRef.current = true;
    }
  }
  function restoreLinkedHistory() {
    let next = historyRef.current.present;
    const restored = new Set<string>();
    for (const node of next.nodes) {
      if (!node.preset_id || restored.has(node.preset_id)) continue;
      const record =
        presetEdits.current[node.preset_id] ||
        presetRecords.current[node.preset_id];
      if (!record?.compatible) continue;
      restored.add(node.preset_id);
      const edited = {
        ...record,
        settings: structuredClone(node.settings || {}),
      };
      presetEdits.current[node.preset_id] = edited;
      next = synchronizePreset(next, edited);
    }
    historyRef.current.update(next, false);
  }
  function synchronize(preset: ParameterPreset) {
    const next = synchronizePreset(historyRef.current.present, preset);
    change(next);
  }
  function rememberPreset(record: ParameterPreset, ownRename = false) {
    const draft = presetEdits.current[record.preset_id];
    // Preserve pending values and their base revision on a refresh/conflict.
    if (draft) {
      if (ownRename) {
        presetEdits.current[record.preset_id] = {
          ...draft,
          name: record.name,
          revision: record.revision,
        };
        presetRecords.current[record.preset_id] = {
          ...presetRecords.current[record.preset_id],
          name: record.name,
          revision: record.revision,
        };
        invalidatePresets((v) => v + 1);
      }
      return;
    }
    presetRecords.current[record.preset_id] = record;
    synchronize(record);
    invalidatePresets((v) => v + 1);
  }
  function bindingFor(nodeId: string | null, moduleId: string): PresetBinding {
    const id = nodeId
      ? historyRef.current.present.nodes.find((n) => n.id === nodeId)?.preset_id
      : moduleSelection[moduleId] ||
        modules.find((m) => m.manifest.module_id === moduleId)
          ?.default_preset_id;
    return {
      id,
      record: id
        ? presetEdits.current[id] || presetRecords.current[id]
        : undefined,
      dirty: !!id && !!presetEdits.current[id],
      link: (record) => linkPreset(nodeId, moduleId, record),
      remember: rememberPreset,
      track: (task) => {
        presetOperations.current.add(task);
        const finished = () => presetOperations.current.delete(task);
        task.then(finished, finished);
      },
    };
  }
  function linkPreset(
    nodeId: string | null,
    moduleId: string,
    record: ParameterPreset | null,
  ) {
    const effective =
      record && (presetEdits.current[record.preset_id] || record);
    if (record && !presetEdits.current[record.preset_id])
      presetRecords.current[record.preset_id] = record;
    if (nodeId) {
      const next = structuredClone(historyRef.current.present);
      const node = next.nodes.find((n) => n.id === nodeId)!;
      if (effective) {
        node.preset_id = effective.preset_id;
        node.settings = presetValues(effective);
      } else delete node.preset_id;
      change(next);
    } else if (effective) {
      setModuleSelection((current) => ({
        ...current,
        [moduleId]: effective.preset_id,
      }));
    }

    invalidatePresets((v) => v + 1);
  }
  function openModuleSettings(m: Module) {
    setModuleId(m.manifest.module_id);
    setExpanded(true);
    setTab("module");
  }
  async function resetModule(m: Module) {
    const id = m.default_preset_id!;
    const record: ParameterPreset = await api(
      `modules/${m.manifest.module_id}/presets/${id}?private=true`,
    );
    presetRecords.current[id] = record;
    const values = {
      ...defaults(m.settings_schema),
      ...(record.settings?.profile_id
        ? { profile_id: record.settings.profile_id }
        : {}),
    };
    editPreset(id, values);
    await saveTable(id);
    notify("notice", "moduleReset");
  }
  async function removeModule(m: Module, confirmation: string) {
    const id = m.manifest.module_id;
    await api(`modules/${id}`, "DELETE", { confirmation });
    const value: Workspace = await api("workspace");
    workspaceRef.current = value;
    setWorkspace(value);
    const next = {
      ...withoutModule(historyRef.current.present, id),
      revision: value.configuration.graph.revision,
    };
    // Preserve unrelated unsaved edits, but discard history that could bring
    // deleted module nodes or parameter tables back into the editor.
    historyRef.current.reset(next);
    setGraph(historyRef.current.present);
    presetRecords.current = Object.fromEntries(
      Object.entries(presetRecords.current).filter(
        ([, p]) => p.module_id !== id,
      ),
    );
    presetEdits.current = Object.fromEntries(
      Object.entries(presetEdits.current).filter(([, p]) => p.module_id !== id),
    );
    setModuleSelection((current) =>
      Object.fromEntries(Object.entries(current).filter(([key]) => key !== id)),
    );
    const dirty = hasUnsavedGraphChanges(
      next,
      value.configuration.graph,
      routesRef.current,
      value.configuration.routes,
      hasLinkedTableEdits(next),
    );
    dirtyRef.current = dirty;
    setDirty(dirty);
    setSelected((current) =>
      next.nodes.some((n) => n.id === current) ? current : null,
    );
    setCompiled(null);
    await refresh();
    if (moduleId === m.manifest.module_id) setModuleId("");
    notify("notice", "moduleRemoved");
  }
  async function add(m: Module) {
    const record: ParameterPreset = await api(
      `modules/${m.manifest.module_id}/presets/${m.default_preset_id}?private=true&version=${m.manifest.module_version}`,
    );
    presetRecords.current[record.preset_id] = record;
    const g = historyRef.current.present,
      id = freshNodeId(m.manifest.module_id, g);
    const n: GraphNode = {
      id,
      type: m.manifest.module_id,
      module_version: m.manifest.module_version,
      preset_id: record.preset_id,
      settings: structuredClone(
        (presetEdits.current[record.preset_id] || record).settings || {},
      ),
      position: {
        x: 70 + (g.nodes.length % 3) * 270,
        y: 330 + Math.floor(g.nodes.length / 3) * 50,
      },
    };
    change({ ...g, nodes: [...g.nodes, n] });
    setSelected(id);
    setTab("graph");
  }
  function addEndpoint(type: string) {
    const g = historyRef.current.present;
    const id = freshNodeId(type, g);
    change({
      ...g,
      execution: "dag",
      nodes: [
        ...g.nodes,
        {
          id,
          type,
          position: {
            x: 70 + (g.nodes.length % 3) * 270,
            y: 330 + Math.floor(g.nodes.length / 3) * 50,
          },
        },
      ],
    });
    setSelected(id);
  }
  async function hot(id: string, values: Record<string, unknown>) {
    const m = modules.find(
      (m) =>
        m.manifest.module_id ===
        historyRef.current.present.nodes.find((n) => n.id === id)?.type,
    );
    if (!m) return;
    const state = await api(`nodes/${id}/parameters`);
    const node = historyRef.current.present.nodes.find((n) => n.id === id)!;
    const table = node.preset_id && presetRecords.current[node.preset_id];
    if (table) {
      const current = await synchronizeConfiguration();
      const result = await api(`nodes/${id}/preset`, "POST", {
        preset_id: table.preset_id,
        preset_revision: table.revision,
        expected_revision: state.parameter_revision,
        configuration_revision: current.configuration.revision,
      });
      if (workspaceRef.current?.active_profile_id !== current.active_profile_id)
        throw new Error("workspace_changed");
      const updated = { ...current, configuration: result.configuration };
      workspaceRef.current = updated;
      setWorkspace(updated);
      const changed = hasUnsavedGraphChanges(
        historyRef.current.present,
        result.configuration.graph,
        routesRef.current,
        result.configuration.routes,
        hasLinkedTableEdits(historyRef.current.present),
      );
      dirtyRef.current = changed;
      setDirty(changed);
    } else {
      await api(`nodes/${id}/parameters`, "PATCH", {
        change: hotChange(m.settings_schema, values),
        expected_revision: state.parameter_revision,
      });
    }
    notify("notice", "hotPending");
  }
  async function saveAndHot(id: string, version?: string) {
    const selectedNode = historyRef.current.present.nodes.find(
      (n) => n.id === id,
    )!;
    if (selectedNode.preset_id)
      await saveTable(selectedNode.preset_id, version);
    const graph = historyRef.current.present;
    const node = graph.nodes.find((n) => n.id === id)!;
    const active = new Set(
      metrics?.runtime.nodes?.map((n: { id: string }) => n.id),
    );
    const targets = node.preset_id
      ? graph.nodes.filter(
          (n) =>
            n.type === node.type &&
            n.preset_id === node.preset_id &&
            active.has(n.id),
        )
      : [node];
    if (!targets.length) throw new Error("live_parameters_node_not_applied");
    for (const target of targets) await hot(target.id, target.settings || {});
    await refresh();
    notify("notice", "parametersSavedHot");
  }
  async function saveWorkbench(
    request: WorkbenchSave,
  ): Promise<WorkbenchSaved> {
    const active = workspaceRef.current;
    await Promise.all([...presetOperations.current]);
    if (
      !active ||
      workspaceRef.current?.active_profile_id !== active.active_profile_id
    )
      throw new Error("workspace_changed");
    const saved: WorkbenchSaved = await api(
      "endpoint-devices/parameters",
      "PUT",
      request,
    );
    const current = workspaceRef.current;
    if (
      !current ||
      current.active_profile_id !== active.active_profile_id ||
      current.configuration.revision > saved.configuration.revision
    )
      return saved;
    for (const record of saved.saved_presets) {
      const id = record.preset_id;
      const before = presetRecords.current[id];
      const edit = presetEdits.current[id];
      if (
        edit &&
        before &&
        edit.revision === before.revision &&
        edit.revision + 1 === record.revision &&
        edit.module_version === record.module_version
      ) {
        presetEdits.current[id] = {
          ...edit,
          revision: record.revision,
          settings: rebaseParameterValues(
            edit.settings || {},
            before.settings || {},
            record.settings || {},
          ),
        };
      }
      presetRecords.current[id] = record;
    }
    historyRef.current.rebase((draft) =>
      rebaseGraphParameters(
        draft,
        current.configuration.graph,
        saved.configuration.graph,
      ),
    );
    const present = historyRef.current.present;
    const updated = { ...current, configuration: saved.configuration };
    workspaceRef.current = updated;
    setWorkspace(updated);
    setGraph(present);
    const changed = hasUnsavedGraphChanges(
      present,
      saved.configuration.graph,
      routesRef.current,
      saved.configuration.routes,
      hasLinkedTableEdits(present),
    );
    dirtyRef.current = changed;
    setDirty(changed);
    return saved;
  }
  async function withUpload(
    file: File,
    operation: (id: string) => Promise<any>,
  ) {
    const { file_id } = await upload(file);
    try {
      await operation(file_id);
    } catch (e) {
      await api("uploads/" + file_id, "DELETE");
      throw e;
    }
  }
  function explain(value: string) {
    const publicCode = value.replace(/^Error: /, "");
    const presetKey = presetErrorKey(publicCode);
    if (presetKey) return t(presetKey);
    const moduleKey = moduleErrorKey(publicCode);
    if (moduleKey) return t(moduleKey);
    const deviceKey = deviceErrorKey(value);
    if (deviceKey) return t(deviceKey);
    const mappings: Record<string, string> = {
      authentication_required: "loginError",
      workspace_changed: "staleWorkspace",
      configuration_revision_conflict: "conflict",
      module_in_use: "module_in_use",
      "module version is used by active/prepared/LKG graph": "moduleReferenced",
      "stop devices before switching configurations": "stopBeforeSwitch",
      stop_devices_before_apply: "stopBeforeApply",
      runtime_revision_conflict: "runtimeConflict",
      live_workbench_session_changed: "workbenchSessionChanged",
      live_workbench_save_target_changed: "workbenchNoSaveTarget",
      live_workbench_shared_preset_conflict: "workbenchSharedConflict",
      live_workbench_invalid_change: "workbenchInvalidValues",
      "parameter revision conflict or pending change":
        "workbenchRevisionConflict",
      processing_graph_active: "cannotDeleteActiveGraph",
      "configuration switch unavailable while a control job/transaction is active":
        "busySwitch",
    };
    const match = Object.keys(mappings).find((key) => value.includes(key));
    return match ? t(mappings[match]) : t(value);
  }
  if (!locale.confirmed)
    return (
      <div className="language-shell">
        <div className="brand">
          <BrandMark aria-hidden="true" />
          ObliviousMic
        </div>
        <LanguagePage first change={(language) => locale.choose(language)} />
      </div>
    );
  if (!authenticated)
    return (
      <div className="login">
        <div className="brand">
          <BrandMark aria-hidden="true" />
          ObliviousMic
        </div>
        <h1>{t("loginTitle")}</h1>
        <p>{t("loginHint")}</p>
        <form
          onSubmit={(e) => {
            e.preventDefault();
            void manualLogin().catch((error) =>
              reportError(String(error), true),
            );
          }}
        >
          <input
            aria-label={t("token")}
            type="password"
            value={token}
            onChange={(e) => setToken(e.target.value)}
            autoComplete="off"
            placeholder={t("token")}
          />
          <button>
            {t("login")}
            <ChevronRight size={16} />
          </button>
        </form>
        <button
          className="text"
          onClick={() =>
            locale.choose(
              Object.keys(languageCatalogs)[
                (Object.keys(languageCatalogs).indexOf(locale.language) + 1) %
                  Object.keys(languageCatalogs).length
              ],
            )
          }
        >
          <Languages size={16} />
          {t("selectLanguage")}
        </button>
        {loginError && <p className="error">{explain(loginError)}</p>}
      </div>
    );
  const names: Record<string, string> = {
    home: "home",
    graph: "graph",
    library: "library",
    module: "moduleSettings",
    soundboard: "soundboardTitle",
    offline: "offline",
    jobs: "jobs",
    settings: "settings",
    language: "language",
  };
  const heading: Record<string, string> = {
    soundboard: "soundboardTitle",
    home: "homeTitle",
    graph: "graphTitle",
    library: "libraryTitle",
    module: "moduleSettings",
    offline: "offlineTitle",
    jobs: "jobs",
    settings: "settingsTitle",
    language: "selectLanguage",
  };
  const hints: Record<string, string> = {
    soundboard: "soundboardHint",
    home: "homeHint",
    graph: "graphHint",
    library: "libraryHint",
    module: "moduleHint",
    offline: "offlineHint",
    jobs: "jobsHint",
    settings: "settingsHint",
    language: "languageHint",
  };
  const nav = (id: string, label: string, Icon: typeof Workflow) => (
    <button
      key={id}
      className={"nav " + (tab === id ? "active" : "")}
      aria-label={t(label)}
      aria-current={tab === id ? "page" : undefined}
      onClick={() => setTab(id)}
    >
      <Icon size={18} />
      <span className="nav-label">{t(label)}</span>
      {tab === id && <ChevronRight size={14} />}
    </button>
  );
  const currentGraphStatus =
    graphStatus?.workspace_profile_id === workspace?.active_profile_id &&
    graphStatus?.configuration_revision === workspace?.configuration.revision
      ? graphStatus
      : null;
  const pendingTables = hasLinkedTableEdits(graph);
  const endpointSession = metrics?.endpoint_devices;
  const workbenchSessionId =
    workspace &&
    (metrics?.workspace_profile_id ?? null) === workspace.active_profile_id &&
    endpointSession?.state === "running" &&
    endpointSession.graph_id === graph.graph_id &&
    !["safe", "idle", "failed", "disposed"].includes(metrics?.runtime.state)
      ? endpointSession.session_id || null
      : null;
  const graphHasChanges = workspace
    ? hasUnsavedGraphChanges(
        graph,
        workspace.configuration.graph,
        routes,
        workspace.configuration.routes,
        pendingTables,
      )
    : true;
  const graphApplying =
    !!submittedGraphJob.current &&
    jobs.some(
      (j) =>
        j.job_id === submittedGraphJob.current?.id &&
        ["queued", "running"].includes(effectiveJobState(j)),
    );
  const layoutOnly =
    !!workspace &&
    graphHasChanges &&
    !hasProcessingGraphChanges(
      graph,
      workspace.configuration.graph,
      routes,
      workspace.configuration.routes,
      pendingTables,
    );
  const graphReady = graphReadyForStart({
    connected: serviceConnected,
    status: currentGraphStatus,
    metrics,
    workspace,
    applying: graphApplying,
  });
  return (
    <div className="app">
      <aside className="sidebar" data-ui="sidebar">
        <div className="brand">
          <ThemeEasterEgg
            unlocked={() => notify("notice", "masqueradeUnlocked")}
            failed={(error) => notify("error", String(error))}
          />
          <div>
            ObliviousMic<small>LOCAL AUDIO LAB</small>
          </div>
        </div>
        <div className="workspace">
          <GraphReadyLight ready={graphReady} />
          {workspaceProfiles.find(
            (p) => p.profile_id === workspace?.active_profile_id,
          )?.name || t("workspace")}
          <small>{t("graphRuntime")}</small>
        </div>
        <nav>
          {nav("home", "home", HomeIcon)}
          {nav("graph", "graph", Workflow)}
          <button
            className={"nav " + (tab === "library" ? "active" : "")}
            aria-label={t("library")}
            aria-expanded={libraryExpanded}
            aria-controls="library-subnav"
            onClick={() => {
              setLibraryExpanded((v) => !v);
              setLibraryPage("installed");
              setTab("library");
            }}
          >
            <Package size={18} />
            <span className="nav-label">{t("library")}</span>
            {libraryExpanded ? (
              <ChevronDown size={14} />
            ) : (
              <ChevronRight size={14} />
            )}
          </button>
          {libraryExpanded && (
            <div className="module-subnav" id="library-subnav">
              {(["installed", "install"] as const).map((page) => (
                <button
                  key={page}
                  className={
                    tab === "library" && libraryPage === page ? "selected" : ""
                  }
                  aria-current={
                    tab === "library" && libraryPage === page
                      ? "page"
                      : undefined
                  }
                  onClick={() => {
                    setLibraryPage(page);
                    setTab("library");
                  }}
                >
                  {t(
                    page === "installed"
                      ? "installedModules"
                      : "installModules",
                  )}
                </button>
              ))}
            </div>
          )}
          <button
            className={
              "nav " + (["module", "soundboard"].includes(tab) ? "active" : "")
            }
            aria-label={t("moduleSettings")}
            aria-expanded={expanded}
            onClick={() => {
              setExpanded((v) => !v);
              if (!moduleId && modules.length)
                setModuleId(modules[0].manifest.module_id);
              setTab("module");
            }}
          >
            <Settings2 size={18} />
            <span className="nav-label">{t("moduleSettings")}</span>
            {expanded ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
          </button>
          {expanded && (
            <div className="module-subnav">
              <button
                className={tab === "soundboard" ? "selected" : ""}
                onClick={() => setTab("soundboard")}
              >
                {t("soundboardTitle")}
              </button>
              {modules.map((m) => (
                <button
                  key={m.manifest.module_id}
                  className={
                    moduleId === m.manifest.module_id && tab === "module"
                      ? "selected"
                      : ""
                  }
                  onClick={() => {
                    setModuleId(m.manifest.module_id);
                    setTab("module");
                  }}
                >
                  {moduleLabel(m, language)}
                </button>
              ))}
            </div>
          )}

          {nav("offline", "offline", FileAudio)}
          {nav("jobs", "jobs", ClipboardList)}
        </nav>
        <div className="sidebar-settings">
          <button
            className={"text " + (tab === "settings" ? "active" : "")}
            aria-label={t("settings")}
            onClick={() => setTab("settings")}
          >
            <Settings size={20} />
            <span>{t("settings")}</span>
          </button>
        </div>
      </aside>
      <main aria-busy={busy} inert={busy} data-ui="main" data-page={tab}>
        <header data-ui="header">
          <div className="breadcrumb">
            {t("workspace")}
            <span>/</span>
            {tab === "module" && detailed
              ? moduleLabel(detailed, language)
              : tab === "library"
                ? t(
                    libraryPage === "installed"
                      ? "installedModules"
                      : "installModules",
                  )
                : t(names[tab])}
          </div>
          <div className="header-tools">
            <button
              className="text language-toggle"
              onClick={() => setTab("language")}
            >
              <Languages size={15} />
              {t("language")} · {languageCatalogs[locale.language].name}
            </button>
            <ServiceConnection connected={serviceConnected} />
          </div>
        </header>
        <section className="page-heading" data-ui="page-heading">
          <div>
            <h1>
              {tab === "module" && detailed
                ? moduleLabel(detailed, language)
                : tab === "library"
                  ? t(
                      libraryPage === "installed"
                        ? "installedModules"
                        : "installModules",
                    )
                  : t(heading[tab])}
            </h1>
            <p>
              {t(
                tab === "library"
                  ? libraryPage === "installed"
                    ? "installedModulesHint"
                    : "installModulesHint"
                  : hints[tab],
              )}
            </p>
          </div>
        </section>
        {tab === "home" && (
          <>
            <RuntimeMonitor
              key={workspace?.active_profile_id || "default"}
              metrics={metrics}
              devices={devices}
              routes={routes}
              modules={modules}
            />
            <Home
              workspace={workspace}
              profiles={workspaceProfiles}
              routes={routes}
              setRoutes={(r) => {
                routesRef.current = r;
                setRoutes(r);
              }}
              devices={devices}
              metrics={metrics}
              system={system}
              switchProfile={(id) => safe(() => switchProfile(id))}
              createProfile={(name) => safe(() => createProfile(name))}
              saveRoutes={() => safe(saveRoutes)}
              device={(start) =>
                safe(() => run(`devices/${start ? "start" : "stop"}`, {}))
              }
              saveConfig={() => safe(saveFull)}
              dirty={
                dirty ||
                JSON.stringify(routes) !==
                  JSON.stringify(workspace?.configuration.routes)
              }
              busy={busy}
              refreshDevices={() => safe(refreshAudioDevices)}
              reloadGraph={reloadGraph}
              refreshLocked={deviceRefreshBlocked(metrics, jobs)}
              endpointControls={
                <EndpointDevices
                  key={workspace?.active_profile_id || "default"}
                  showAllDevices={workspace?.preferences.show_all_devices}
                  metrics={metrics}
                  jobs={jobs}
                  submit={run}
                  execute={safe}
                  refreshDevices={refreshAudioDevices}
                  reloadGraph={reloadGraph}
                  onBindingsSaved={deviceBindingsSaved}
                />
              }
            />
          </>
        )}
        {tab === "graph" && (
          <>
            <GraphEditor
              routes={routes}
              sessionActionsRef={setSessionActionsTarget}
              quickParametersRef={setQuickParametersTarget}
              preferApplied={
                currentGraphStatus?.state === "applied" &&
                (!graphHasChanges || layoutOnly)
              }
              formatRevision={`${workspace?.active_profile_id || "default"}:${metrics?.epoch ?? 0}:${metrics?.active_revision ?? 0}`}
              status={
                <GraphState
                  status={currentGraphStatus}
                  dirty={graphHasChanges}
                  layoutOnly={layoutOnly}
                  applying={graphApplying}
                  metrics={metrics}
                />
              }
              controls={
                <GraphManagement
                  graphs={workspaceProfiles}
                  active={workspace?.active_profile_id ?? null}
                  busy={busy}
                  select={(id) => safe(() => switchProfile(id))}
                  create={createProfile}
                  rename={async (name) => {
                    await api(
                      `processing-graphs/${workspace?.active_profile_id || "default"}`,
                      "PATCH",
                      { name },
                    );
                    await refreshGraphs();
                  }}
                  remove={async (id) => {
                    await api(`processing-graphs/${id || "default"}`, "DELETE");
                    await refreshGraphs();
                  }}
                  duplicate={async (id) => {
                    await api(
                      `processing-graphs/${id || "default"}/copy`,
                      "POST",
                    );
                    await refreshGraphs();
                  }}
                  save={() => safe(saveCurrentConfiguration)}
                  layoutOnly={layoutOnly}
                  explainError={(error) => explain(String(error))}
                  apply={() => safe(validateAndApply)}
                />
              }
              key={`graph:${workspace?.active_profile_id || "default"}`}
              graph={graph}
              modules={modules}
              latestVersions={latestVersions}
              selected={selected}
              select={setSelected}
              change={change}
              commitDrag={commitDrag}
              add={(m) => safe(() => add(m))}
              addEndpoint={addEndpoint}
            />
            <EndpointDevices
              key={`endpoints:${workspace?.active_profile_id || "default"}`}
              sessionActionsTarget={sessionActionsTarget}
              workbench={
                <LiveAudioWorkbench
                  key={workbenchSessionId ?? "stopped"}
                  sessionId={workbenchSessionId}
                  graphId={graph.graph_id}
                  graphName={
                    workspaceProfiles.find(
                      (profile) =>
                        profile.profile_id === workspace?.active_profile_id,
                    )?.name || t("workspace")
                  }
                  metrics={metrics}
                  profiles={profiles}
                  assets={assets}
                  save={saveWorkbench}
                  explain={explain}
                />
              }
              showAllDevices={workspace?.preferences.show_all_devices}
              metrics={metrics}
              jobs={jobs}
              submit={run}
              execute={safe}
              refreshDevices={refreshAudioDevices}
              reloadGraph={reloadGraph}
              onBindingsSaved={deviceBindingsSaved}
            >
              {(deviceControl) => (
                <NodeParameters
                  nodeId={current?.id}
                  quickTarget={quickParametersTarget}
                >
                  {(layout) => {
                    if (mod && current) {
                      const versionNotice = (
                        <NodeVersionNotice
                          node={current}
                          module={mod}
                          busy={busy}
                          upgrade={upgradeSelectedNode}
                        />
                      );
                      return (
                        <ModuleSettings
                          key={`${current.id}:${current.module_version || mod.manifest.module_version}`}
                          module={mod}
                          assets={assets}
                          node
                          binding={bindingFor(current.id, current.type)}
                          edit={(values, version) =>
                            changeNode(current.id, values, version)
                          }
                          save={(version) =>
                            saveTable(
                              historyRef.current.present.nodes.find(
                                (n) => n.id === current.id,
                              )!.preset_id!,
                              version,
                            )
                          }
                          hot={(version) => saveAndHot(current.id, version)}
                          hotBlockReason={liveParameterBlockReason(
                            nodeVersionMatches(current, mod) ? metrics : null,
                            current.id,
                          )}
                          run={run}
                          layout={(editor, quick) =>
                            layout(
                              <>
                                {versionNotice}
                                {editor}
                              </>,
                              <>
                                {versionNotice}
                                {quick}
                              </>,
                            )
                          }
                        />
                      );
                    }
                    return (
                      <NodeEndpointParameters
                        node={current}
                        graphId={graph.graph_id}
                        metrics={metrics}
                        deviceControl={
                          current && deviceControl(current, graph.graph_id)
                        }
                        layout={layout}
                        edit={(values) =>
                          current && changeNode(current.id, values)
                        }
                        remove={() => {
                          if (current) {
                            change({
                              ...graph,
                              nodes: graph.nodes.filter(
                                (n) => n.id !== current.id,
                              ),
                              edges: graph.edges.filter(
                                (edge) =>
                                  ![
                                    edge.from.split(".")[0],
                                    edge.to.split(".")[0],
                                  ].includes(current.id),
                              ),
                            });
                            setSelected(null);
                          }
                        }}
                      />
                    );
                  }}
                </NodeParameters>
              )}
            </EndpointDevices>
            <div className="graph-tools">
              <button
                className="text"
                disabled={!historyRef.current.canUndo}
                onClick={() => moveHistory()}
              >
                <Undo2 size={15} />
                {t("undo")}
              </button>
              <button
                className="text"
                disabled={!historyRef.current.canRedo}
                onClick={() => moveHistory(true)}
              >
                <Redo2 size={15} />
                {t("redo")}
              </button>

              <button
                className="text"
                onClick={() => {
                  const url = URL.createObjectURL(
                    new Blob([JSON.stringify(graph, null, 2)], {
                      type: "application/json",
                    }),
                  );
                  const a = document.createElement("a");
                  a.href = url;
                  a.download = graph.graph_id + ".json";
                  a.click();
                  URL.revokeObjectURL(url);
                }}
              >
                <Download size={14} />
                {t("exportJson")}
              </button>
              <label className="text upload-button">
                <Upload size={14} />
                {t("importJson")}
                <input
                  type="file"
                  aria-label={t("importJson")}
                  accept=".json"
                  onChange={(e) => {
                    const file = e.target.files?.[0];
                    if (file)
                      safe(async () => {
                        const g = JSON.parse(await file.text());
                        await api(`graphs/${g.graph_id}/validate`, "POST", g);
                        change(g);
                      });
                  }}
                />
              </label>
              <select
                aria-label={t("policy")}
                value={policy}
                onChange={(e) => setPolicy(e.target.value)}
              >
                <option value="warm">{t("warm")}</option>
                <option value="cold">{t("cold")}</option>
              </select>
            </div>
            {compiled && (
              <details className="panel report">
                <summary>
                  {t("compileReport")} · {compiled.hash?.slice(0, 12)}
                </summary>
                <pre>{JSON.stringify(compiled, null, 2)}</pre>
              </details>
            )}
          </>
        )}
        {tab === "library" && (
          <ModuleLibrary
            view={libraryPage}
            catalog={catalog}
            jobs={jobs}
            modules={modules}
            packages={packages}
            profiles={profiles}
            assets={assets}
            add={(m) => safe(() => add(m))}
            openSettings={openModuleSettings}
            reset={(m) => safe(() => resetModule(m))}
            remove={removeModule}
            graph={graph}
            run={run}
            refresh={refresh}
            safe={safe}
          />
        )}
        {tab === "module" && detailed && (
          <ModuleSettings
            key={moduleId}
            module={detailed}
            assets={assets}
            binding={bindingFor(null, detailed.manifest.module_id)}
            edit={(values, version) =>
              editPreset(
                bindingFor(null, detailed.manifest.module_id).id!,
                values,
                version,
              )
            }
            save={(version) =>
              saveTable(
                bindingFor(null, detailed.manifest.module_id).id!,
                version,
              )
            }
            hot={async (version) => {
              const id = bindingFor(null, detailed.manifest.module_id).id!;
              const target = historyRef.current.present.nodes.find(
                (n) => n.preset_id === id,
              );
              if (!target) {
                await saveTable(id, version);
                throw new Error("live_parameters_node_not_applied");
              }
              await saveAndHot(target.id, version);
            }}
            hotBlockReason={liveParameterBlockReason(
              metrics,
              historyRef.current.present.nodes.find(
                (n) =>
                  n.preset_id ===
                  bindingFor(null, detailed.manifest.module_id).id,
              )?.id || "",
            )}
            run={run}
          />
        )}
        {tab === "soundboard" && <SoundboardSettings />}
        {tab === "settings" && (
          <SettingsPage
            key={workspace?.preferences.undo_limit}
            limit={workspace?.preferences.undo_limit || 100}
            searchPageSize={workspace?.preferences.search_page_size ?? 20}
            logRetention={workspace?.preferences.log_retention ?? 20}
            changeLogRetention={(value) =>
              safe(async () => {
                const prefs = await api("preferences", "PUT", {
                  log_retention: value,
                });
                const w = { ...workspaceRef.current!, preferences: prefs };
                workspaceRef.current = w;
                setWorkspace(w);
                notify("notice", "saved");
              })
            }
            jobs={jobs}
            run={run}
            changeSearchPageSize={(value) =>
              safe(async () => {
                const prefs = await api("preferences", "PUT", {
                  search_page_size: value,
                });
                const w = { ...workspaceRef.current!, preferences: prefs };
                workspaceRef.current = w;
                setWorkspace(w);
                notify("notice", "saved");
              })
            }
            showAllDevices={workspace?.preferences.show_all_devices ?? false}
            changeDeviceList={(value) =>
              safe(async () => {
                const prefs = await api("preferences", "PUT", {
                  show_all_devices: value,
                });
                const w = { ...workspaceRef.current!, preferences: prefs };
                workspaceRef.current = w;
                setWorkspace(w);
                notify("notice", "saved");
              })
            }
            changeLimit={(value) =>
              safe(async () => {
                const prefs = await api("preferences", "PUT", {
                  undo_limit: value,
                });
                historyRef.current.setLimit(value);
                const w = { ...workspaceRef.current!, preferences: prefs };
                workspaceRef.current = w;
                setWorkspace(w);
                notify("notice", "saved");
              })
            }
            language={() => setTab("language")}
          />
        )}
        {tab === "language" && (
          <LanguagePage
            change={(language) =>
              safe(async () => {
                await api("preferences", "PUT", { language });
                locale.choose(language);
                notify("notice", "saved");
                setTab("home");
              })
            }
          />
        )}
        {tab === "offline" && (
          <EndpointOffline
            key={workspace?.active_profile_id || "default"}
            graph={graph}
            submit={run}
            execute={safe}
          />
        )}
        {tab === "jobs" && (
          <Jobs
            jobs={jobs}
            cancel={(id) => safe(() => api(`jobs/${id}/cancel`, "POST", {}))}
          />
        )}
        <footer>
          <span>
            ObliviousMic {system?.version} · Epoch {metrics?.epoch || 0} ·
            Module API v1
          </span>
        </footer>
      </main>
      <NotificationStack
        notifications={notifications}
        explain={explain}
        dismiss={dismissNotification}
      />
    </div>
  );
}
createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <I18nProvider>
      <ThemeProvider>
        <App />
      </ThemeProvider>
    </I18nProvider>
  </React.StrictMode>,
);
