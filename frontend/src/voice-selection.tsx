import { useState } from "react";
import { useLocale } from "./i18n";
import type { Profile } from "./types";

export function withVoice(values: Record<string, unknown>, id: string) {
  const result: Record<string, unknown> = { ...values, profile_id: id };
  for (const key of ["model_asset", "model_path", "reference_path"]) {
    if (key in result) result[key] = "";
  }
  return result;
}

export function VoiceSelection({
  profiles,
  value,
  change,
  create,
  manage,
}: {
  profiles: Profile[];
  value: string;
  change: (id: string) => void;
  create: (name: string) => Promise<Profile | null>;
  manage?: () => void;
}) {
  const { t } = useLocale();
  const [name, setName] = useState(""),
    [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  return (
    <section className="panel form-panel voice-selection">
      <h3>{t("voiceIdentity")}</h3>
      <p>{t("voiceBindingHint")}</p>
      <label>
        {t("selectVoice")}
        <select
          aria-label={t("selectVoice")}
          value={value}
          onChange={(e) => change(e.target.value)}
        >
          <option value="">{t("select")}</option>
          {profiles
            .filter((p) => p.name)
            .map((p) => (
              <option key={p.profile_id} value={p.profile_id}>
                {p.name}
              </option>
            ))}
        </select>
      </label>
      <form
        className="inline-form"
        onSubmit={async (e) => {
          e.preventDefault();
          setBusy(true);
          setError("");
          try {
            const p = await create(name);
            if (p) {
              change(p.profile_id);
              setName("");
            }
          } catch (e) {
            setError(String(e));
          } finally {
            setBusy(false);
          }
        }}
      >
        <input
          required
          maxLength={128}
          aria-label={t("newVoiceName")}
          placeholder={t("newVoiceName")}
          value={name}
          onChange={(e) => setName(e.target.value)}
        />
        <button disabled={busy}>{t("createVoice")}</button>
        {manage && (
          <button type="button" className="secondary" onClick={manage}>
            {t("manageVoices")}
          </button>
        )}
      </form>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
    </section>
  );
}
