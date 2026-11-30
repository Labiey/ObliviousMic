import { useState } from "react";
import { Activity, ExternalLink, Languages } from "lucide-react";
import { useLocale } from "./i18n";
import { languageCatalogs } from "./translations";
import { ThemePanel } from "./themes";
import type { Job } from "./types";
export function LanguagePage({
  change,
  first = false,
}: {
  change: (language: string) => void;
  first?: boolean;
}) {
  const { language, t } = useLocale();
  const [choice, setChoice] = useState(language);
  return (
    <section
      className={
        "panel form-panel language-page " + (first ? "first-language" : "")
      }
    >
      <Languages size={30} />
      <h1>{t("selectLanguage")}</h1>
      <p>{t("languageHint")}</p>
      <div className="language-options">
        {Object.entries(languageCatalogs).map(([id, locale]) => (
          <button
            className={"secondary " + (choice === id ? "chosen" : "")}
            key={id}
            onClick={() => setChoice(id)}
          >
            {locale.name}
            <small>{id}</small>
          </button>
        ))}
      </div>
      <button onClick={() => change(choice)}>
        {t(first ? "continue" : "save")}
      </button>
    </section>
  );
}
export function SettingsPage({
  limit,
  changeLimit,
  language,
  showAllDevices,
  changeDeviceList,
  searchPageSize = 20,
  changeSearchPageSize = async () => {},
  logRetention,
  changeLogRetention,
  run,
  jobs,
}: {
  limit: number;
  changeLimit: (value: number) => void;
  language: () => void;
  showAllDevices: boolean;
  changeDeviceList: (value: boolean) => Promise<unknown>;
  searchPageSize?: number;
  changeSearchPageSize?: (value: number) => Promise<unknown>;
  logRetention: number;
  changeLogRetention: (value: number) => Promise<unknown>;
  run?: (path: string, payload: any) => Promise<any>;
  jobs?: Job[];
}) {
  const { t } = useLocale();
  const [value, setValue] = useState(limit);
  const [savingDevices, setSavingDevices] = useState(false);
  const [pageSize, setPageSize] = useState(searchPageSize);
  const [savingSearch, setSavingSearch] = useState(false);
  return (
    <>
      <ThemePanel run={run} jobs={jobs} />
      <section
        className="panel form-panel settings-panel"
        aria-label={t("settings")}
      >
        <div className="settings-row">
          <strong>{t("language")}</strong>
          <button className="secondary" onClick={language}>
            <Languages size={16} />
            {t("selectLanguage")}
          </button>
        </div>
        <div className="settings-row">
          <strong>{t("runtimeDiagnostics")}</strong>
          <a
            className="secondary settings-health-link"
            href="/health"
            target="_blank"
            rel="noreferrer"
          >
            <Activity size={16} aria-hidden="true" />
            {t("openHealth")}
            <ExternalLink size={14} aria-hidden="true" />
          </a>
        </div>
        <LogRetention
          key={logRetention}
          count={logRetention}
          save={changeLogRetention}
        />
        <div className="settings-row">
          <div>
            <label htmlFor="settings-search-size">{t("searchPageSize")}</label>
            <p id="settings-search-hint">{t("searchPageSizeHint")}</p>
          </div>
          <div className="settings-actions">
            <select
              id="settings-search-size"
              aria-describedby="settings-search-hint"
              value={pageSize}
              onChange={(e) => setPageSize(Number(e.target.value))}
            >
              {[10, 20, 50].map((n) => (
                <option key={n} value={n}>
                  {n}
                </option>
              ))}
            </select>
            <button
              disabled={savingSearch}
              onClick={async () => {
                setSavingSearch(true);
                try {
                  await changeSearchPageSize(pageSize);
                } finally {
                  setSavingSearch(false);
                }
              }}
            >
              {t("save")}
            </button>
          </div>
        </div>
        <div className="settings-row">
          <div>
            <label htmlFor="settings-all-devices">{t("showAllDevices")}</label>
            <p id="settings-devices-hint">{t("deviceListHint")}</p>
          </div>
          <input
            id="settings-all-devices"
            aria-describedby="settings-devices-hint"
            type="checkbox"
            checked={showAllDevices}
            disabled={savingDevices}
            onChange={async (event) => {
              setSavingDevices(true);
              try {
                await changeDeviceList(event.target.checked);
              } finally {
                setSavingDevices(false);
              }
            }}
          />
        </div>
        <div className="settings-row">
          <div>
            <label htmlFor="settings-undo-limit">{t("undoLimit")}</label>
            <p id="settings-undo-hint">{t("undoHint")}</p>
          </div>
          <div className="settings-actions">
            <select
              id="settings-undo-limit"
              aria-describedby="settings-undo-hint"
              value={value}
              onChange={(e) => setValue(Number(e.target.value))}
            >
              {[10, 25, 50, 100, 200, 500].map((n) => (
                <option key={n}>{n}</option>
              ))}
            </select>
            <button onClick={() => changeLimit(value)}>{t("save")}</button>
          </div>
        </div>
        <div className="settings-support">
          <p>{t("supportText")}</p>
          <p>{t("audioSafety")}</p>
          <a
            className="text"
            href="/THIRD_PARTY_LICENSES.txt"
            target="_blank"
            rel="noreferrer"
          >
            {t("licenses")}
          </a>
          <small>
            {t("localEndpoint")} · {location.origin}
          </small>
        </div>
      </section>
    </>
  );
}

function LogRetention({
  count,
  save,
}: {
  count: number;
  save: (value: number) => Promise<unknown>;
}) {
  const { t } = useLocale();
  const [value, setValue] = useState(String(count));
  const [busy, setBusy] = useState(false);
  const number = Number(value);
  const valid = Number.isSafeInteger(number) && number >= 1;
  return (
    <form
      className="settings-row"
      onSubmit={async (event) => {
        event.preventDefault();
        if (busy || !valid || number === count) return;
        setBusy(true);
        try {
          await save(number);
        } finally {
          setBusy(false);
        }
      }}
    >
      <div>
        <label htmlFor="settings-log-retention">{t("logRetention")}</label>
        <p id="settings-log-hint">{t("logRetentionHint")}</p>
      </div>
      <div className="settings-actions">
        <input
          id="settings-log-retention"
          aria-describedby="settings-log-hint"
          type="number"
          min={1}
          step={1}
          required
          value={value}
          disabled={busy}
          onChange={(event) => setValue(event.target.value)}
        />
        <button disabled={!valid || busy || number === count}>
          {t("save")}
        </button>
      </div>
    </form>
  );
}
