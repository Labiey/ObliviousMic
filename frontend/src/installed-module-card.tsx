import { Plus, Settings2, RotateCcw, Trash2 } from "lucide-react";
import { useLocale } from "./i18n";
import type { Graph, Module } from "./graph";
import {
  catalogDescription,
  moduleLabel,
  type CatalogEntry,
} from "./catalog-presentation";
import { compareVersions } from "./catalog-state";
import { ModuleInstallationInfo } from "./module-installation-info";

const builtinDescriptions: Record<string, string> = {
  "core.delay": "installedDelayDescription",
  "core.gate": "installedGateDescription",
  "core.merge": "installedMergeDescription",
  "core.volume": "installedVolumeDescription",
  "org.obliviousmic.loudness": "installedLoudnessDescription",
};

export function InstalledModuleCard({
  module: m,
  entry,
  packages,
  graph,
  busy,
  add,
  openSettings,
  reset,
  remove,
  activate,
  uninstall,
}: {
  module: Module;
  entry?: CatalogEntry;
  packages: Record<string, any>[];
  graph: Graph;
  busy: boolean;
  add: () => void;
  openSettings: () => void;
  reset: () => void;
  remove: () => void;
  activate: (version: string) => void;
  uninstall: (version: string) => void;
}) {
  const { language, t } = useLocale();
  const id = m.manifest.module_id;
  const installed = packages
    .filter((p) => p.module_id === id)
    .sort((a, b) => compareVersions(b.version, a.version));
  const description = entry
    ? catalogDescription(entry, language)
    : t(builtinDescriptions[id] || "installedModuleDescriptionFallback");
  return (
    <article className="panel catalog-card installed-module-card">
      <header className="catalog-card-heading">
        <h3>{moduleLabel(m, language)}</h3>
        <ModuleInstallationInfo hint={m.installation_hint} />
        {entry ? (
          <span className="pill catalog-license">{entry.license}</span>
        ) : (
          <span className="pill">
            {t(installed.length ? "installedLocalPackage" : "installedBuiltin")}
          </span>
        )}
      </header>
      <span className="catalog-publisher">{m.publisher || "unknow"}</span>
      <p className="catalog-card-description">{description}</p>
      {m.unavailable && (
        <p className="catalog-card-warning">
          {t("moduleEnvironmentUnavailable")}
        </p>
      )}
      {!!m.missing_dependencies.length && (
        <p className="catalog-card-warning">
          {t("missingDependencies")}: {m.missing_dependencies.join(", ")}
        </p>
      )}
      <footer className="catalog-card-footer installed-module-footer">
        <div className="catalog-versions">
          <span>
            {t("current")} <strong>v{m.manifest.module_version}</strong>
          </span>
          {entry && (
            <span>
              {t("catalogLatestVersion")} <strong>v{entry.version}</strong>
            </span>
          )}
        </div>
        <div className="installed-module-primary-actions">
          <button
            className="secondary"
            disabled={
              busy || m.unavailable || m.missing_dependencies.length > 0
            }
            onClick={add}
          >
            <Plus size={15} />
            {t("add")}
          </button>
          <button
            className="secondary"
            disabled={m.unavailable}
            onClick={openSettings}
          >
            <Settings2 size={15} />
            {t("openModuleSettings")}
          </button>
        </div>
      </footer>
      <details className="installed-module-management">
        <summary>
          {t("manageModule")}
          {installed.length > 1 && (
            <span className="pill">
              {t("moduleVersionCount", { count: installed.length })}
            </span>
          )}
        </summary>
        <div className="installed-module-secondary-actions">
          <button
            className="text"
            disabled={busy || m.unavailable}
            title={t("resetModuleHint")}
            onClick={reset}
          >
            <RotateCcw size={14} />
            {t("resetModule")}
          </button>
          {!!installed.length && (
            <button
              className="text danger"
              disabled={busy}
              title={t("removeModuleHint")}
              onClick={remove}
            >
              <Trash2 size={14} />
              {t("removeModule")}
            </button>
          )}
        </div>
        <code className="installed-module-id">{id}</code>
        <div className="installed-module-ports">
          {m.manifest.ports.inputs.map((p) => (
            <span key={p.id}>
              {p.kind} → {p.id}
            </span>
          ))}
        </div>
        <small>
          {m.actions.length} {t("actions")}
        </small>
        {installed.map((p) => (
          <div className="package-row" key={p.version}>
            <span>
              v{p.version} {p.active && "· " + t("current")}
            </span>
            <button
              className="text"
              disabled={busy || p.active || !!p.unavailable_module}
              onClick={() => activate(p.version)}
            >
              {t("activate")}
            </button>
            <button
              className="text danger"
              disabled={
                busy ||
                installed.length <= 1 ||
                graph.nodes.some(
                  (n) =>
                    n.type === id &&
                    (n.module_version || m.manifest.module_version) ===
                      p.version,
                )
              }
              title={t(
                installed.length <= 1
                  ? "moduleLastVersionHint"
                  : graph.nodes.some(
                        (n) =>
                          n.type === id &&
                          (n.module_version || m.manifest.module_version) ===
                            p.version,
                      )
                    ? "moduleReferenced"
                    : "uninstallModuleVersionHint",
              )}
              onClick={() => uninstall(p.version)}
            >
              {t("uninstallModuleVersion")}
            </button>
          </div>
        ))}
      </details>
    </article>
  );
}
