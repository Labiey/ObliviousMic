import { useEffect, useState } from "react";
import { api } from "./api";
import { useLocale } from "./i18n";
import { moduleErrorKey } from "./module-errors";
import type { NodeParameterLayout } from "./node-parameters";

type Application = { pid: number; name: string };
type ApplicationStatus = {
  settings: Record<string, unknown>;
  state: string;
  error?: string;
  target_pid?: number;
};

export function LiveApplicationAudioSettings({
  endpoint,
  graphId,
  status,
}: {
  endpoint: string;
  graphId: string;
  status: ApplicationStatus;
}) {
  const [values, set] = useState(status.settings);
  useEffect(() => {
    set(status.settings);
  }, [status.settings.application, status.settings.process_id]);
  return (
    <ApplicationAudioSettings
      values={values}
      set={set}
      live={{ endpoint, graphId, status }}
    />
  );
}

export function ApplicationAudioSettings({
  values,
  set,
  live,
  layout,
}: {
  values: Record<string, unknown>;
  set: (values: Record<string, unknown>) => void;
  live?: { endpoint: string; graphId: string; status: ApplicationStatus };
  layout?: NodeParameterLayout;
}) {
  const { t } = useLocale();
  const [apps, setApps] = useState<Application[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [available, setAvailable] = useState(true);
  const [switching, setSwitching] = useState(false);
  const [switched, setSwitched] = useState(false);
  const selected = String(values.application || "");
  async function refresh() {
    setBusy(true);
    setError("");
    try {
      const result = await api("audio-applications");
      setApps(result.applications);
      setAvailable(result.supported);
    } catch (error) {
      const code = String(error).replace(/^Error: /, "");
      setError(t(moduleErrorKey(code) || "applicationAudioListFailed"));
    } finally {
      setBusy(false);
    }
  }
  useEffect(() => {
    void refresh();
  }, []);
  const editor = (
    <section className="setup-panel application-audio-settings">
      {!available && <p role="alert">{t("applicationAudioRequiresWindows")}</p>}
      <label>
        {t("applicationAudioApplication")}
        <select
          aria-label={t("applicationAudioApplication")}
          disabled={busy || !available}
          value={selected + ":" + Number(values.process_id || 0)}
          onChange={(event) => {
            const [application, process] = event.target.value.split(":");
            set({ application, process_id: Number(process) });
          }}
        >
          <option value=":0">{t("applicationAudioChoose")}</option>
          {selected &&
            !apps.some(
              (app) =>
                app.name === selected &&
                (apps.filter((other) => other.name === app.name).length > 1
                  ? app.pid
                  : 0) === Number(values.process_id || 0),
            ) && (
              <option value={selected + ":" + Number(values.process_id || 0)}>
                {selected}
                {Number(values.process_id || 0)
                  ? " · PID " + Number(values.process_id)
                  : ""}
              </option>
            )}
          {apps.map((app) => {
            const multiple =
              apps.filter((other) => other.name === app.name).length > 1;
            const pid = multiple ? app.pid : 0;
            return (
              <option key={app.pid} value={app.name + ":" + pid}>
                {app.name}
                {multiple ? " · PID " + app.pid : ""}
              </option>
            );
          })}
        </select>
      </label>
      <button
        className="secondary"
        disabled={busy}
        onClick={() => void refresh()}
      >
        {t("applicationAudioRefresh")}
      </button>
      <p className="muted">{t("applicationAudioSessionHint")}</p>
      <details>
        <summary>{t("applicationAudioManual")}</summary>
        <label>
          {t("applicationAudioApplication")}
          <input
            value={selected}
            placeholder="music.exe"
            maxLength={244}
            onChange={(event) =>
              set({ ...values, application: event.target.value })
            }
          />
        </label>
        <label>
          PID · {t("applicationAudioPidHint")}
          <input
            type="number"
            min={0}
            max={4294967295}
            value={Number(values.process_id || 0)}
            onChange={(event) =>
              set({ ...values, process_id: Number(event.target.value) })
            }
          />
        </label>
      </details>
      {live && (
        <>
          <p className="muted" role="status">
            {t(
              live.status.state === "capturing"
                ? "applicationAudioCapturing"
                : "applicationAudioWaiting",
            )}
            {live.status.settings.application
              ? " · " + live.status.settings.application
              : ""}
            {live.status.target_pid ? " · PID " + live.status.target_pid : ""}
          </p>
          {live.status.error && (
            <p className="muted">
              {t(
                moduleErrorKey(live.status.error) ||
                  "applicationAudioOpenFailed",
              )}
            </p>
          )}
          <button
            disabled={switching || !available}
            onClick={async () => {
              setSwitching(true);
              setError("");
              setSwitched(false);
              try {
                await api(
                  `endpoint-devices/applications/${encodeURIComponent(live.endpoint)}`,
                  "POST",
                  {
                    graph_id: live.graphId,
                    settings: values,
                  },
                );
                setSwitched(true);
              } catch (error) {
                setError(
                  t(
                    moduleErrorKey(String(error).replace(/^Error: /, "")) ||
                      "applicationAudioSwitchFailed",
                  ),
                );
              } finally {
                setSwitching(false);
              }
            }}
          >
            {t("applicationAudioSwitch")}
          </button>
          {switched && (
            <small role="status">{t("applicationAudioSwitched")}</small>
          )}
        </>
      )}
      <p className="muted">
        {t(live ? "applicationAudioLiveHint" : "applicationAudioSaveHint")}
      </p>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
    </section>
  );
  return layout ? layout(editor) : editor;
}
