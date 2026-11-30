export type Job = {
  created_at?: string | null;
  started_at?: string | null;
  finished_at?: string | null;
  updated_at?: string | null;
  recorded_at?: string | null;
  job_id: string;
  kind: string;
  state: string;
  phase: string;
  progress: number;
  result?: Record<string, any>;
  error?: string;
  error_code?: string;
  committed: boolean;
  committing?: boolean;
  target?: {
    package_type: "module" | "theme";
    package_id: string;
    version?: string;
  };
};
export type Profile = {
  profile_id: string;
  name: string;
  modules: string[];
  artifacts?: Record<string, string[]>;
};
export type WorkspaceSummary = { profile_id: string | null; name: string };
export type GraphStatus = {
  workspace_profile_id: string | null;
  configuration_revision: number;
  state: "not_applied" | "applying" | "saved_not_applied" | "applied";
};
export type Asset = {
  sha256: string;
  source_model_id: string;
  module_id: string;
};
export type MergeWarning = {
  id: string;
  at: string;
  node_id: string;
  port: string;
  code?: string;
  dropped_ms?: number;
};
export type Metrics = {
  active_revision: number;
  last_known_good_revision: number;
  epoch: number;
  runtime: Record<string, any> & { merge_warnings?: MergeWarning[] };
  resources: Record<string, any>;
  devices: Record<string, any>;
  endpoint_devices?: Record<string, any>;
  requires_named_device_controls?: boolean;
  process?: Record<string, any>;
  transactions: Record<string, any>[];
  workspace_profile_id?: string | null;
  startup_errors?: { kind?: string; error: string }[];
};
export type DeviceSelection = string | null;
export type Routes = {
  input_device: DeviceSelection;
  output_device: DeviceSelection;
  sample_rate: number;
  output_sample_rate: number;
  channels: number;
  output_channels: number;
};
export type Configuration = {
  workspace_schema: 1;
  profile_id: string | null;
  revision: number;
  graph: import("./graph").Graph;
  routes: Routes;
  device_bindings: Record<
    "inputs" | "outputs",
    Record<string, DeviceSelection>
  >;
  updated_at: string;
};
export type Workspace = {
  linked_presets?: import("./parameter-presets").ParameterPreset[];
  active_profile_id: string | null;
  configuration: Configuration;
  preferences: {
    language: string;
    undo_limit: number;
    show_all_devices: boolean;
    search_page_size?: number;
    log_retention: number;
  };
};
export type SystemInfo = {
  version: string;
  module_api: string;
  python: string;
  os: string;
  architecture: string;
  processor: string;
  logical_cpus: number | null;
};
