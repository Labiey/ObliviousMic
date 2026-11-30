import type { CatalogEntry } from "./catalog-presentation";
import type { Module } from "./graph";

type CatalogIdentity = { module_id: string; version: string; sha256: string };

// Module API v1 versions are three numeric components, without prereleases.
export function compareVersions(a: string, b: string): number {
  const left = a.split(".").map(BigInt);
  const right = b.split(".").map(BigInt);
  for (let i = 0; i < 3; i++) {
    if (left[i] !== right[i]) return left[i] > right[i] ? 1 : -1;
  }
  return 0;
}

export function isModuleVersion(value: unknown): value is string {
  return typeof value === "string" && /^\d+\.\d+\.\d+$/.test(value);
}

export function latestModuleVersions(
  modules: readonly Module[],
  packages: ReadonlyArray<Record<string, any>>,
  catalog: ReadonlyArray<
    Pick<CatalogEntry, "module_id" | "version" | "compatible">
  >,
): ReadonlyMap<string, string> {
  const latest = new Map<string, string>();
  const releases = [
    ...modules.map(({ manifest }) => ({
      module_id: manifest.module_id,
      version: manifest.module_version,
    })),
    ...packages,
    ...catalog.filter((entry) => entry.compatible),
  ];
  for (const { module_id, version } of releases) {
    const previous = latest.get(module_id);
    if (
      isModuleVersion(version) &&
      (!previous || compareVersions(version, previous) > 0)
    )
      latest.set(module_id, version);
  }
  return latest;
}

export function catalogInstallState(
  entry: CatalogIdentity,
  packages: ReadonlyArray<Record<string, any>>,
): {
  status: "available" | "update" | "installed" | "conflict";
  installedVersion?: string;
} {
  const installed = packages
    .filter((p) => p.module_id === entry.module_id)
    .sort((a, b) => compareVersions(b.version, a.version));
  if (!installed.length) return { status: "available" };
  const installedVersion = installed[0].version;
  const sameVersion = installed.find((p) => p.version === entry.version);
  // Retain immutable package checks even when other versions are installed.
  if (sameVersion && sameVersion.bundle_sha256 !== entry.sha256)
    return { status: "conflict", installedVersion };
  return {
    status:
      sameVersion || compareVersions(installedVersion, entry.version) >= 0
        ? "installed"
        : "update",
    installedVersion,
  };
}
