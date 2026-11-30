import { useEffect, useId, useState } from "react";
import { FolderOpen } from "lucide-react";
import { api } from "./api";
import { useLocale } from "./i18n";
import { ConfigurationActions } from "./configuration-actions";
import { HotkeyRecorder } from "./hotkey-recorder";
import { moduleErrorKey } from "./module-errors";
import type { NodeParameterLayout } from "./node-parameters";

export type SoundClip = {
  id: string;
  name: string;
  hotkey: string;
  path: string;
};
type Library = {
  revision: number;
  entries: SoundClip[];
  overlap: boolean;
  fade_ms: number;
  locked: boolean;
};

export function SoundboardSettings({
  layout,
}: {
  layout?: NodeParameterLayout;
}) {
  const { t } = useLocale();
  const id = useId();
  const [library, setLibrary] = useState<Library | null>(null);
  const [selected, setSelected] = useState("");
  const [dirty, setDirty] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [fadeMs, setFadeMs] = useState("0");
  const invalidFade =
    fadeMs.trim() === "" ||
    !Number.isInteger(Number(fadeMs)) ||
    Number(fadeMs) < 0 ||
    Number(fadeMs) > 10000;
  const entries = library?.entries || [];
  const chosen = entries.find((entry) => entry.id === selected);
  const locked = busy || !library || library.locked;
  function explain(error: unknown) {
    const code = String(error).replace(/^Error: /, "");
    return t(moduleErrorKey(code) || code);
  }
  async function reload() {
    try {
      const data = (await api("soundboard")) as Library;
      setLibrary(data);
      setFadeMs(String(data.fade_ms));
      setSelected(data.entries[0]?.id || "");
      setDirty(false);
    } catch (error) {
      setError(explain(error));
    }
  }
  useEffect(() => {
    void reload();
  }, []);
  function edit(next: SoundClip[]) {
    if (!library) return;
    setLibrary({ ...library, entries: next });
    setDirty(true);
    setError("");
  }
  function patch(id: string, value: Partial<SoundClip>) {
    edit(
      entries.map((entry) =>
        entry.id === id ? { ...entry, ...value } : entry,
      ),
    );
  }
  async function nameEntry(name: string, create: boolean) {
    if (
      entries.some(
        (entry) =>
          entry.name.toLocaleLowerCase() === name.toLocaleLowerCase() &&
          (create || entry.id !== selected),
      )
    )
      throw new Error(t("soundboardDuplicate"));
    if (create) {
      if (entries.length >= 64) throw new Error(t("soundboardEntryLimit"));
      const id = crypto.randomUUID();
      edit([...entries, { id, name, hotkey: "", path: "" }]);
      setSelected(id);
    } else patch(selected, { name });
  }
  async function choose(id: string) {
    setSelected(id);
    setBusy(true);
    setError("");
    try {
      const file = await api("soundboard/pick-audio", "POST");
      if (!file.cancelled) patch(id, { path: file.path });
    } catch (error) {
      setError(explain(error));
    } finally {
      setBusy(false);
    }
  }
  async function save() {
    if (!library || invalidFade) return;
    setBusy(true);
    setError("");
    try {
      setLibrary(
        await api("soundboard", "PUT", {
          revision: library.revision,
          entries,
          overlap: library.overlap,
          fade_ms: Number(fadeMs),
        }),
      );
      setDirty(false);
    } catch (error) {
      setError(explain(error));
    } finally {
      setBusy(false);
    }
  }
  const editor = (viewId: string) => (
    <section
      className="setup-panel soundboard-manager"
      aria-label={t("soundboardTitle")}
    >
      <div className="soundboard-toolbar">
        <ConfigurationActions
          kind="clip"
          name={chosen?.name || ""}
          disabled={locked}
          deleteBlocked={!chosen ? "soundboardSelect" : undefined}
          create={(name) => nameEntry(name, true)}
          rename={(name) => nameEntry(name, false)}
          remove={async () => {
            edit(entries.filter((entry) => entry.id !== selected));
            setSelected(
              entries.find((entry) => entry.id !== selected)?.id || "",
            );
          }}
        />
      </div>
      {library?.locked && <p role="status">{t("soundboardStopBeforeEdit")}</p>}
      <label>
        <input
          type="checkbox"
          checked={library?.overlap || false}
          disabled={locked}
          onChange={(event) => {
            if (!library) return;
            setLibrary({ ...library, overlap: event.target.checked });
            setDirty(true);
            setError("");
          }}
        />
        {t("soundboardOverlap")}
      </label>
      <p>{t("soundboardOverlapHint")}</p>
      <p>{t("soundboardEscapeHint")}</p>
      <label className="soundboard-fade">
        {t("soundboardFade")}
        <input
          type="number"
          min={0}
          max={10000}
          step={1}
          value={fadeMs}
          disabled={locked}
          aria-invalid={invalidFade}
          aria-describedby={`${viewId}-fade-hint`}
          onChange={(event) => {
            setFadeMs(event.target.value);
            setDirty(true);
            setError("");
          }}
        />
      </label>
      <p id={`${viewId}-fade-hint`}>{t("soundboardFadeHint")}</p>
      {invalidFade && (
        <p role="alert" className="error">
          {t("soundboardFadeInvalid")}
        </p>
      )}
      <div className="soundboard-table-scroll">
        <table className="soundboard-table">
          <thead>
            <tr>
              <th>{t("soundboardName")}</th>
              <th>{t("soundboardHotkey")}</th>
              <th>{t("soundboardPath")}</th>
            </tr>
          </thead>
          <tbody>
            {entries.map((entry) => (
              <tr
                key={entry.id}
                onClick={() => setSelected(entry.id)}
                className={entry.id === selected ? "selected" : ""}
              >
                <td>
                  <label>
                    <input
                      type="radio"
                      name={`${viewId}-selection`}
                      checked={selected === entry.id}
                      onChange={() => setSelected(entry.id)}
                    />
                    {entry.name}
                  </label>
                </td>
                <td>
                  <fieldset disabled={locked}>
                    <HotkeyRecorder
                      value={entry.hotkey}
                      label={t("soundboardRecordHotkey", { name: entry.name })}
                      hint={t("soundboardHotkeySaveHint")}
                      change={(hotkey) => patch(entry.id, { hotkey })}
                    />
                  </fieldset>
                </td>
                <td>
                  <button
                    type="button"
                    className="secondary soundboard-path"
                    disabled={locked}
                    title={entry.path || t("soundboardChooseFile")}
                    onClick={() => void choose(entry.id)}
                  >
                    <FolderOpen size={16} aria-hidden="true" />
                    <span>{entry.path || t("soundboardChooseFile")}</span>
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {library && !entries.length && <p>{t("soundboardEmpty")}</p>}
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      <div className="soundboard-toolbar">
        <button
          type="button"
          disabled={locked || !dirty || invalidFade}
          onClick={() => void save()}
        >
          {t("saveSettings")}
        </button>
        <button
          type="button"
          className="text"
          disabled={busy}
          onClick={() => void reload()}
        >
          {t(dirty ? "soundboardDiscardRefresh" : "soundboardReload")}
        </button>
      </div>
    </section>
  );
  return layout ? layout(editor(id), editor(`${id}-quick`)) : editor(id);
}
