import type { Job } from "./types";
import type { InstallationHint } from "./module-installation-info";

export function packageInstallKey(item: {
  package_type: string;
  package_id: string;
}) {
  return `${item.package_type}:${item.package_id}`;
}

export function packageInstalling(item: PackageEntry, jobs: Job[]) {
  return jobs.some(
    (job) =>
      job.target &&
      ["queued", "running"].includes(job.state) &&
      packageInstallKey(job.target) === packageInstallKey(item),
  );
}

export type PackageEntry = {
  selection_id: string;
  package_type: "module" | "theme";
  package_id: string;
  version: string;
  name: string | null;
  display_names: Record<string, string>;
  description: string | null;
  descriptions: Record<string, string>;
  publisher: string;
  repository: string;
  repository_id: number;
  license: string;
  sha256: string;
  bytes: number;
  compatible: boolean;
  installation_hint?: InstallationHint;
  conflict: boolean;
  official: boolean;
  check_state: string;
};
export type SearchPage = {
  entries: PackageEntry[];
  next_cursor: string | null;
  online_pending?: boolean;
  has_more: boolean;
  cache: {
    state: string;
    updated_at: string | null;
    commit: string | null;
    error?: string | null;
  };
  errors: string[];
  page_size: number;
  query: string;
  kind: "module" | "theme";
};
export type FeedState = {
  entries: PackageEntry[];
  loading: boolean;
  cursor: string | null;
  errors: string[];
  cache: SearchPage["cache"] | null;
};
export const packageKey = (entry: PackageEntry) =>
  `${entry.package_type}:${entry.repository_id}:${entry.package_id}`;
export function packageText(
  values: Record<string, string> | undefined,
  fallback: string | null,
  language: string,
) {
  return (
    values?.[language]?.trim() ||
    values?.en?.trim() ||
    fallback?.trim() ||
    "unknow"
  );
}
export function mergePackages(
  current: PackageEntry[],
  incoming: PackageEntry[],
) {
  const merged = new Map(current.map((item) => [packageKey(item), item]));
  for (const item of incoming) {
    const prior = merged.get(packageKey(item));
    if (!prior) merged.set(packageKey(item), item);
    else if (prior.version !== item.version) {
      const a = prior.version.split(".").map(Number),
        b = item.version.split(".").map(Number);
      const position = a.findIndex((v, i) => v !== b[i]);
      if (position >= 0 && b[position] > a[position])
        merged.set(packageKey(item), item);
    }
  }
  const sources = new Map<string, Set<number>>();
  for (const item of merged.values()) {
    const key = `${item.package_type}:${item.package_id}`;
    if (!sources.has(key)) sources.set(key, new Set());
    sources.get(key)!.add(item.repository_id);
  }
  return [...merged.values()].map((item) => ({
    ...item,
    conflict:
      item.conflict ||
      sources.get(`${item.package_type}:${item.package_id}`)!.size > 1,
  }));
}

/** Generation checks cover APIs that finish after an AbortSignal was ignored. */
export class SearchFeed {
  state: FeedState = {
    entries: [],
    loading: false,
    cursor: null,
    errors: [],
    cache: null,
  };
  changed: (state: FeedState) => void = () => {};
  private generation = 0;
  private controller?: AbortController;
  private query = "";
  private kind: "module" | "theme" = "module";
  constructor(
    private request: (
      payload: object,
      signal: AbortSignal,
    ) => Promise<SearchPage>,
  ) {}
  cancel() {
    this.generation++;
    this.controller?.abort();
  }
  invalidate() {
    this.cancel();
    this.state = {
      entries: [],
      loading: true,
      cursor: null,
      errors: [],
      cache: null,
    };
    this.changed(this.state);
  }
  reset(query: string, kind: "module" | "theme", refresh = false) {
    this.cancel();
    this.query = query;
    this.kind = kind;
    return this.load({ query, kind, refresh, local_first: true }, false);
  }
  more() {
    if (this.state.loading) return Promise.resolve();
    return this.state.cursor
      ? this.load({ cursor: this.state.cursor }, true)
      : this.reset(this.query, this.kind, true);
  }
  private async load(payload: object, append: boolean) {
    const generation = this.generation;
    const controller = new AbortController();
    this.controller = controller;
    this.state = {
      ...this.state,
      ...(append ? {} : { entries: [], cursor: null }),
      loading: true,
      errors: [],
    };
    this.changed(this.state);
    try {
      const page = await this.request(payload, controller.signal);
      if (generation !== this.generation) return;
      if (!append && page.online_pending && page.next_cursor) {
        this.receive(page, false, true);
        this.changed(this.state);
        const online = await this.request(
          { cursor: page.next_cursor },
          controller.signal,
        );
        if (generation !== this.generation) return;
        this.receive(online, true, false);
      } else {
        this.receive(page, append, false);
      }
    } catch (error) {
      if (
        generation !== this.generation ||
        (error instanceof Error && error.name === "AbortError")
      )
        return;
      this.state = { ...this.state, loading: false, errors: [String(error)] };
    }
    if (generation === this.generation) this.changed(this.state);
  }
  private receive(page: SearchPage, append: boolean, loading: boolean) {
    const entries = mergePackages(append ? this.state.entries : [], page.entries);
    this.state = {
      entries,
      loading,
      cursor: page.next_cursor,
      errors: [
        ...page.errors,
        ...(page.cache.state === "empty" && page.cache.error && !entries.length
          ? [page.cache.error]
          : []),
      ],
      cache: page.cache,
    };
  }
}

export function packageErrorKey(error: unknown): string {
  const code = String(error);
  if (/package_search_expired|package_selection_expired/.test(code))
    return "packageSearchExpired";
  if (/package_selection_changed/.test(code)) return "packageSelectionChanged";
  if (/package_source_conflict/.test(code)) return "packageSourceConflict";
  if (/github_rate_limited/.test(code)) return "packageRateLimited";
  if (/github_search_limit/.test(code)) return "packageSearchLimit";
  if (/package_integrity_failed|package_declaration_mismatch/.test(code))
    return "packageIntegrityFailed";
  return "packageSearchUnavailable";
}
