import { useEffect, useState } from "react";
import { api } from "./api";
import { useLocale } from "./i18n";

export type ThemeLabel = string | Record<string, string>;
export type ThemeField = {
  id: string;
  label: ThemeLabel;
  description?: ThemeLabel;
  type: "color" | "number" | "select" | "toggle" | "image" | "text";
  default: unknown;
  variable?: string;
  minimum?: number;
  maximum?: number;
  step?: number;
  unit?: string;
  options?: { value: string; label: ThemeLabel }[];
};
type Configuration = {
  revision: number;
  groups: { id: string; label: ThemeLabel; fields: ThemeField[] }[];
  images: string[];
  values: Record<string, any>;
};
export function themeLabel(
  value: ThemeLabel | undefined,
  language: string,
  fallback = "",
) {
  return typeof value === "string"
    ? value
    : value?.[language] || value?.en || fallback;
}

export function ThemeSettingField({
  field,
  value,
  images,
  change,
}: {
  field: ThemeField;
  value: any;
  images: string[];
  change: (value: unknown) => void;
}) {
  const { language, t } = useLocale();
  const title = themeLabel(field.label, language, field.id);
  const inherited = value === null || value === undefined;
  const [themeColor, setThemeColor] = useState("#808080");
  useEffect(() => {
    if (field.type !== "color" || !field.variable) return;
    const refresh = () => {
      const color = getComputedStyle(document.documentElement)
        .getPropertyValue(field.variable!)
        .trim();
      if (/^#[a-f\d]{6}/i.test(color)) setThemeColor(color.slice(0, 7));
    };
    refresh();
    const observer = new MutationObserver(refresh);
    observer.observe(document.head, { childList: true });
    observer.observe(document.documentElement, { attributes: true });
    return () => observer.disconnect();
  }, [field.type, field.variable, value]);
  return (
    <div className="theme-setting-field">
      <label>
        <span>
          {title}
          {field.unit && <small>{field.unit}</small>}
        </span>
        {field.type === "color" ? (
          <div className="theme-color-input">
            <input
              type="color"
              aria-label={title}
              value={
                typeof value === "string" && /^#[a-f\d]{6}/i.test(value)
                  ? value.slice(0, 7)
                  : themeColor
              }
              onChange={(e) => change(e.target.value)}
            />
            <input
              aria-label={title + " HEX"}
              value={value ?? ""}
              placeholder={t("themeInherit")}
              maxLength={9}
              onChange={(e) => change(e.target.value || null)}
            />
          </div>
        ) : field.type === "select" || field.type === "image" ? (
          <select
            value={value ?? ""}
            onChange={(e) => change(e.target.value || null)}
          >
            <option value="">{t("themeInherit")}</option>
            {field.type === "image"
              ? images.map((image) => (
                  <option key={image} value={image}>
                    {image.replace(/^assets\//, "")}
                  </option>
                ))
              : field.options?.map((option) => (
                  <option key={option.value} value={option.value}>
                    {themeLabel(option.label, language, option.value)}
                  </option>
                ))}
          </select>
        ) : field.type === "toggle" ? (
          <input
            type="checkbox"
            checked={!!value}
            onChange={(e) => change(e.target.checked)}
          />
        ) : (
          <input
            type={field.type === "number" ? "number" : "text"}
            value={
              typeof value === "number" && !Number.isFinite(value)
                ? ""
                : (value ?? "")
            }
            placeholder={t("themeInherit")}
            min={field.minimum}
            max={field.maximum}
            step={field.step ?? 1}
            maxLength={120}
            onChange={(e) =>
              change(
                field.type === "number"
                  ? e.target.value === ""
                    ? null
                    : Number(e.target.value)
                  : e.target.value,
              )
            }
          />
        )}
      </label>
      {field.description && (
        <small>{themeLabel(field.description, language)}</small>
      )}
      {!inherited && (
        <button className="text" onClick={() => change(null)}>
          {t("themeInherit")}
        </button>
      )}
    </div>
  );
}

export function ThemeSettings({
  theme,
  apply,
  saved,
}: {
  theme: { id: string; version: string; settings_revision?: number };
  apply: (theme: any) => Promise<void>;
  saved: () => Promise<void>;
}) {
  const { language, t } = useLocale();
  const [config, setConfig] = useState<Configuration | null>(null);
  const [values, setValues] = useState<Record<string, any>>({});
  const [pending, setPending] = useState(false),
    [error, setError] = useState("");
  const [previewing, setPreviewing] = useState(false),
    [notice, setNotice] = useState("");
  const path = `themes/${theme.id}/${theme.version}`;
  function clearPreview() {
    document.querySelector("#obmic-theme-preview")?.remove();
    setPreviewing(false);
  }
  useEffect(() => {
    let stopped = false;
    api(path + "/settings")
      .then((result) => {
        if (!stopped) {
          setConfig(result);
          setValues(result.values);
        }
      })
      .catch((e) => {
        if (!stopped) setError(String(e));
      });
    return () => {
      stopped = true;
      document.querySelector("#obmic-theme-preview")?.remove();
    };
  }, [path]);
  async function perform(operation: () => Promise<void>) {
    setPending(true);
    setError("");
    setNotice("");
    try {
      await operation();
    } catch (e) {
      setError(String(e).replace(/^Error: /, ""));
    } finally {
      setPending(false);
    }
  }
  return (
    <section className="theme-customization" data-ui="theme-settings">
      <h4>{t("themeCustomize")}</h4>
      <p>{t("themeCustomizeHint")}</p>
      {error && (
        <p className="danger" role="alert">
          {t(error)}
        </p>
      )}
      {notice && <p role="status">{t(notice)}</p>}
      {!config && !error && <p>{t("themeSettingsLoading")}</p>}
      {config && (
        <>
          <fieldset disabled={pending}>
            {config.groups.map((group) => (
              <details key={group.id} open className="theme-setting-group">
                <summary>{themeLabel(group.label, language, group.id)}</summary>
                <div className="theme-setting-grid">
                  {group.fields.map((field) => (
                    <ThemeSettingField
                      key={field.id}
                      field={field}
                      value={values[field.id]}
                      images={config.images}
                      change={(value) =>
                        setValues((current) => ({
                          ...current,
                          [field.id]: value,
                        }))
                      }
                    />
                  ))}
                </div>
              </details>
            ))}
          </fieldset>
          <div className="theme-setting-actions">
            <button
              disabled={pending}
              onClick={() =>
                void perform(async () => {
                  if (
                    Object.values(values).some(
                      (value) =>
                        typeof value === "number" && !Number.isFinite(value),
                    )
                  )
                    throw new Error("theme_setting_invalid");
                  const result: Configuration = await api(
                    path + "/settings",
                    "PUT",
                    { values, expected_revision: config.revision },
                  );
                  setConfig(result);
                  setValues(result.values);
                  await apply({ ...theme, settings_revision: result.revision });
                  clearPreview();
                  await saved();
                  setNotice("themeSettingsSaved");
                })
              }
            >
              {t("themeSaveAppearance")}
            </button>
            <button
              className="secondary"
              disabled={pending}
              onClick={() =>
                void perform(async () => {
                  if (
                    Object.values(values).some(
                      (value) =>
                        typeof value === "number" && !Number.isFinite(value),
                    )
                  )
                    throw new Error("theme_setting_invalid");
                  const result = await api(path + "/preview", "POST", {
                    values,
                  });
                  clearPreview();
                  const style = document.createElement("style");
                  style.id = "obmic-theme-preview";
                  style.textContent = result.css;
                  document.head.append(style);
                  setPreviewing(true);
                })
              }
            >
              {t("themePreviewChanges")}
            </button>
            <button
              className="text"
              disabled={pending || !previewing}
              onClick={clearPreview}
            >
              {t("themeCancelPreview")}
            </button>
            <button
              className="text"
              disabled={pending}
              onClick={() => {
                clearPreview();
                setValues(
                  Object.fromEntries(
                    config.groups.flatMap((group) =>
                      group.fields.map((field) => [field.id, field.default]),
                    ),
                  ),
                );
              }}
            >
              {t("themeRestoreDefaults")}
            </button>
          </div>
          {previewing && <small role="status">{t("themePreviewHint")}</small>}
        </>
      )}
    </section>
  );
}
