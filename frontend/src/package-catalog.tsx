import { useEffect, useRef, useState } from "react";
import { Search, X } from "lucide-react";
import { api } from "./api";
import { useLocale } from "./i18n";
import { catalogInstallState } from "./catalog-state";
import {
  SearchFeed,
  packageErrorKey,
  packageKey,
  packageInstallKey,
  packageInstalling,
  packageText,
  type FeedState,
  type PackageEntry,
} from "./package-search";
import type { Job } from "./types";
import {
  ModuleInstallDetails,
  ModuleInstallationInfo,
} from "./module-installation-info";

export function PackageCard({
  item,
  packages,
  busy,
  install,
  lastJob,
}: {
  item: PackageEntry;
  packages: Record<string, any>[];
  busy: boolean;
  install: () => void;
  lastJob?: Job;
}) {
  const { language, t } = useLocale();
  const state = catalogInstallState(
    { module_id: item.package_id, version: item.version, sha256: item.sha256 },
    packages,
  );
  const conflict = item.conflict || state.status === "conflict";
  const installed = conflict
    ? undefined
    : packages.find(
        (p) =>
          p.module_id === item.package_id &&
          p.version === item.version &&
          p.bundle_sha256 === item.sha256,
      );
  const hint = item.installation_hint && {
    ...item.installation_hint,
    local: installed?.environment_readiness,
  };
  return (
    <article
      className="panel catalog-card"
      data-package-source={item.repository_id}
    >
      <header className="catalog-card-heading">
        <h3>{packageText(item.display_names, item.name, language)}</h3>
        {item.package_type === "module" && (
          <ModuleInstallationInfo hint={hint} />
        )}
        <span className="pill catalog-license">{item.license || "unknow"}</span>
      </header>
      <a
        className="catalog-publisher"
        href={`https://github.com/${item.repository}`}
        target="_blank"
        rel="noreferrer"
        title={item.repository}
      >
        {item.publisher || "unknow"}
      </a>
      <p className="catalog-card-description">
        {packageText(item.descriptions, item.description, language)}
      </p>
      {conflict && (
        <p className="catalog-card-warning">{t("packageSourceConflict")}</p>
      )}
      {lastJob?.error_code && (
        <ModuleInstallDetails
          code={lastJob.error_code}
          details={lastJob.result}
        />
      )}
      <footer className="catalog-card-footer">
        <div className="catalog-versions">
          <span>
            {t("catalogLatestVersion")} <strong>v{item.version}</strong>
          </span>
          <span>
            {state.installedVersion
              ? t("installedModuleVersion", { version: state.installedVersion })
              : t("catalogNotInstalled")}
          </span>
        </div>
        <button
          disabled={
            busy || !item.compatible || conflict || state.status === "installed"
          }
          onClick={install}
        >
          {busy
            ? t("packageInstalling")
            : conflict
              ? t("differentModulePackage")
              : !item.compatible
                ? t("incompatibleFramework")
                : state.status === "installed"
                  ? t("installed")
                  : state.status === "update"
                    ? t("updateModuleVersion", { version: item.version })
                    : t("downloadInstall")}
        </button>
      </footer>
    </article>
  );
}

export function PackageCatalog({
  kind = "module",
  packages,
  run,
  jobs = [],
}: {
  kind?: "module" | "theme";
  packages: Record<string, any>[];
  run: (path: string, payload: any) => Promise<any>;
  jobs?: Job[];
}) {
  const { t, language } = useLocale();
  const [query, setQuery] = useState(""),
    [installing, setInstalling] = useState<string[]>([]),
    [installError, setInstallError] = useState("");
  const submitted = useRef(new Map<string, string | null>());
  useEffect(() => {
    let changed = false;
    for (const [key, id] of submitted.current) {
      if (
        id &&
        !jobs.some(
          (job) =>
            job.job_id === id && ["queued", "running"].includes(job.state),
        )
      ) {
        submitted.current.delete(key);
        changed = true;
      }
    }
    if (changed) setInstalling([...submitted.current.keys()]);
  }, [jobs]);
  const [feed] = useState(
    () =>
      new SearchFeed((payload, signal) =>
        api("packages/search", "POST", payload, signal),
      ),
  );
  const [state, setState] = useState<FeedState>(feed.state);
  useEffect(() => {
    feed.changed = setState;
    feed.invalidate();
    const timer = setTimeout(() => void feed.reset(query, kind), 300);
    return () => {
      clearTimeout(timer);
      feed.cancel();
    };
  }, [query, kind, feed]);
  const errors = [...state.errors, ...(installError ? [installError] : [])];
  return (
    <section
      className="module-catalog package-catalog"
      aria-label={t(kind === "module" ? "searchModules" : "searchThemes")}
    >
      <div className="module-search">
        <Search size={20} aria-hidden="true" />
        <input
          type="search"
          aria-label={t(kind === "module" ? "searchModules" : "searchThemes")}
          placeholder={t("packageSearchPlaceholder")}
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
        {query && (
          <button
            className="text"
            aria-label={t("clearSearch")}
            onClick={() => setQuery("")}
          >
            <X size={18} />
          </button>
        )}
      </div>
      <div className="catalog-toolbar">
        <strong>
          {t(
            query.trim()
              ? "packageSearchResults"
              : state.cache?.state === "empty" && state.entries.length
                ? "packageAvailableCatalog"
                : "packagePopular",
          )}
        </strong>
        <button
          className="text"
          disabled={state.loading}
          onClick={() => void feed.reset(query, kind, true)}
        >
          {t(kind === "module" ? "refreshCatalog" : "refreshThemeCatalog")}
        </button>
      </div>
      {state.cache && (
        <small className="catalog-cache-state">
          {t(
            state.cache.state === "cached"
              ? "packageCached"
              : state.cache.state === "empty"
                ? state.entries.length
                  ? "packageCatalogFallback"
                  : "packageCatalogEmpty"
                : "packageCatalogUpdated",
            {
              time: state.cache.updated_at
                ? new Date(state.cache.updated_at).toLocaleString(language)
                : "unknow",
            },
          )}
        </small>
      )}
      {kind === "module" && (
        <small className="install-code-hint">{t("installCodeHint")}</small>
      )}
      {errors.map((error, index) => (
        <p className="error" role="alert" key={index}>
          {t(packageErrorKey(error))}
        </p>
      ))}
      {!state.loading && !errors.length && !state.entries.length && (
        <p role="status">
          {t(kind === "module" ? "noModulesFound" : "noThemesFound")}
        </p>
      )}
      <div className="cards catalog-cards">
        {state.entries.map((item) => (
          <PackageCard
            key={packageKey(item)}
            item={item}
            packages={packages}
            lastJob={jobs.find(
              (job) =>
                job.target?.package_type === item.package_type &&
                job.target.package_id === item.package_id &&
                job.target.version === item.version,
            )}
            busy={
              installing.includes(packageInstallKey(item)) ||
              packageInstalling(item, jobs)
            }
            install={async () => {
              const key = packageInstallKey(item);
              if (submitted.current.has(key) || packageInstalling(item, jobs))
                return;
              submitted.current.set(key, null);
              setInstalling([...submitted.current.keys()]);
              setInstallError("");
              try {
                const job = await run("packages/install", {
                  selection_id: item.selection_id,
                  trusted: true,
                });
                if (["queued", "running"].includes(job.state)) {
                  submitted.current.set(key, job.job_id);
                } else {
                  submitted.current.delete(key);
                }
              } catch (error) {
                submitted.current.delete(key);
                setInstallError(String(error));
              } finally {
                setInstalling([...submitted.current.keys()]);
              }
            }}
          />
        ))}
      </div>
      <div className="package-load-more">
        {state.loading && (
          <span role="status">
            {t(kind === "module" ? "loadingModules" : "loadingThemes")}
          </span>
        )}
        {(state.cursor || errors.length > 0) && (
          <button
            className="secondary"
            disabled={state.loading}
            onClick={() => void feed.more()}
          >
            {t(errors.length ? "packageRetry" : "packageLoadMore")}
          </button>
        )}
      </div>
    </section>
  );
}
