import {
  createContext,
  useContext,
  useEffect,
  useState,
  useRef,
  type ReactNode,
} from "react";
import { api } from "./api";
import { useLocale } from "./i18n";
import { ThemeSettings, themeLabel } from "./theme-settings";
import { PackageCatalog } from "./package-catalog";
import type { Job } from "./types";

type Theme = {
  id: string;
  version: string;
  name: string | null;
  author: string;
  license: string;
  mode: "light" | "dark";
  builtin: boolean;
  description?: string;
  display_names?: Record<string, string>;
  preview?: string;
  settings_revision?: number;
  publisher?: string;
  bundle_sha256?: string;
};
type Catalog = { themes: Theme[]; selected: { id: string; version: string } };
const Context = createContext({
  mode: "dark" as "dark" | "light",
  apply: async (_theme: Theme) => {},
});
export const useTheme = () => useContext(Context);

export function ThemeProvider({ children }: { children: ReactNode }) {
  const generation = useRef(0);
  const [mode, setMode] = useState<"light" | "dark">(() =>
    typeof document !== "undefined" &&
    document.documentElement.dataset.themeMode === "light"
      ? "light"
      : "dark",
  );
  async function apply(theme: Theme) {
    const request = ++generation.current;
    const revision = String(theme.settings_revision ?? 0);
    const href = `/api/v1/themes/${theme.id}/${theme.version}/served.css?settings_revision=${revision}`;
    const current = document.querySelector<HTMLLinkElement>("#obmic-theme");
    if (
      current?.getAttribute("href") === href ||
      (current?.dataset.theme === theme.id &&
        current?.dataset.version === theme.version &&
        current?.dataset.settingsRevision === revision)
    ) {
      setMode(theme.mode);
      return;
    }
    const next = document.createElement("link");
    next.rel = "stylesheet";
    next.href = href;
    next.dataset.theme = theme.id;
    next.dataset.version = theme.version;
    next.dataset.settingsRevision = revision;
    await new Promise<void>((resolve, reject) => {
      next.onload = () => resolve();
      next.onerror = () => {
        next.remove();
        reject(new Error("themeLoadFailed"));
      };
      document.head.append(next);
    });
    if (request !== generation.current) {
      next.remove();
      return;
    }
    document.querySelector("#obmic-theme")?.remove();
    next.id = "obmic-theme";
    document.documentElement.dataset.theme = theme.id;
    document.documentElement.dataset.themeMode = theme.mode;
    setMode(theme.mode);
  }
  return (
    <Context.Provider value={{ mode, apply }}>{children}</Context.Provider>
  );
}
export async function loadSelectedTheme(
  apply: (theme: Theme) => Promise<void>,
) {
  const catalog: Catalog = await api("themes");
  const selected = catalog.themes.find(
    (t) =>
      t.id === catalog.selected.id && t.version === catalog.selected.version,
  );
  if (selected) await apply(selected);
  return catalog;
}
export function ThemePanel({
  run = (path, payload) => api(path, "POST", payload),
  jobs = [],
}: {
  run?: (path: string, payload: any) => Promise<any>;
  jobs?: Job[];
}) {
  const { language, t } = useLocale(),
    { apply } = useTheme();
  const [catalog, setCatalog] = useState<Catalog | null>(null);
  const [browse, setBrowse] = useState(false);
  const finished = useRef(new Set<string>());
  const [pending, setPending] = useState(false),
    [error, setError] = useState("");
  async function perform(operation: () => Promise<void>) {
    setPending(true);
    setError("");
    try {
      await operation();
    } catch (e) {
      setError(String(e));
    } finally {
      setPending(false);
    }
  }
  useEffect(() => {
    const refresh = () =>
      void perform(async () => {
        setCatalog(await loadSelectedTheme(apply));
      });
    refresh();
    window.addEventListener("obmic-themes-changed", refresh);
    return () => window.removeEventListener("obmic-themes-changed", refresh);
  }, []);
  useEffect(() => {
    const completed = jobs.filter(
      (job) =>
        job.kind === "package_install" &&
        job.state === "completed" &&
        !finished.current.has(job.job_id),
    );
    if (!completed.length) return;
    completed.forEach((job) => finished.current.add(job.job_id));
    void loadSelectedTheme(apply)
      .then(setCatalog)
      .catch(() => setError("themeLoadFailed"));
  }, [jobs]);
  async function select(theme: Theme) {
    const before = catalog?.themes.find(
      (t) =>
        t.id === catalog.selected.id && t.version === catalog.selected.version,
    );
    await apply(theme);
    try {
      setCatalog(
        await api("themes/selected", "PUT", {
          id: theme.id,
          version: theme.version,
        }),
      );
    } catch (e) {
      if (before) await apply(before);
      throw e;
    }
  }
  const selectedTheme = catalog?.themes.find(
    (theme) =>
      theme.id === catalog.selected.id &&
      theme.version === catalog.selected.version,
  );
  return (
    <section className="panel form-panel theme-panel">
      <h3>{t("themes")}</h3>
      <p>{t("themeHint")}</p>
      {error && (
        <p role="alert" className="danger">
          {t(error.replace(/^Error: /, ""))}
        </p>
      )}
      <div className="theme-options">
        {catalog?.themes.map((theme) => {
          const selected =
            theme.id === catalog.selected.id &&
            theme.version === catalog.selected.version;
          return (
            <div className="theme-option" key={theme.id + theme.version}>
              {theme.preview && (
                <img
                  className="theme-cover"
                  alt={theme.name || "unknow"}
                  src={`/api/v1/themes/${theme.id}/${theme.version}/${theme.preview}`}
                  loading="lazy"
                />
              )}
              <button
                className={"secondary " + (selected ? "chosen" : "")}
                aria-pressed={selected}
                disabled={pending}
                onClick={() => void perform(() => select(theme))}
              >
                {theme.id === "obmic-day" || theme.id === "obmic-night"
                  ? t(theme.id === "obmic-day" ? "dayTheme" : "nightTheme")
                  : themeLabel(
                      theme.display_names,
                      language,
                      theme.name || "unknow",
                    )}
                <small>
                  v{theme.version} · {theme.publisher || "unknow"} ·{" "}
                  {theme.license || "unknow"}
                </small>
                {selected && <span>{t("current")}</span>}
                {theme.description && <small>{theme.description}</small>}
              </button>
              {!theme.builtin && (
                <button
                  className="text danger"
                  disabled={pending || selected}
                  title={selected ? t("themeSelectBeforeDelete") : undefined}
                  onClick={() =>
                    void perform(async () => {
                      setCatalog(
                        await api(
                          `themes/${theme.id}/${theme.version}`,
                          "DELETE",
                        ),
                      );
                    })
                  }
                >
                  {t("uninstall")}
                </button>
              )}
            </div>
          );
        })}
      </div>
      {selectedTheme && (
        <ThemeSettings
          key={selectedTheme.id + ":" + selectedTheme.version}
          theme={selectedTheme}
          apply={apply}
          saved={async () => setCatalog(await api("themes"))}
        />
      )}
      <button
        className="secondary"
        aria-expanded={browse}
        onClick={() => setBrowse(!browse)}
      >
        {t("findThemes")}
      </button>
      {browse && (
        <PackageCatalog
          kind="theme"
          packages={(catalog?.themes || []).map((theme) => ({
            module_id: theme.id,
            version: theme.version,
            bundle_sha256: theme.bundle_sha256,
          }))}
          run={run}
          jobs={jobs}
        />
      )}
      <label className="settings-control">
        {t("installTheme")}
        <input
          type="file"
          accept=".zip"
          aria-label={t("themeArchive")}
          disabled={pending}
          onChange={(e) => {
            const file = e.target.files?.[0];
            e.target.value = "";
            if (file)
              void perform(async () => {
                const data = new FormData();
                data.append("file", file);
                await api("themes", "POST", data);
                setCatalog(await loadSelectedTheme(apply));
              });
          }}
        />
      </label>
      <small>{t("themePackageHint")}</small>
    </section>
  );
}
