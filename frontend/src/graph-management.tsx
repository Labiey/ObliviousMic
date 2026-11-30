import { Check, Save } from "lucide-react";
import { ConfigurationActions } from "./configuration-actions";
import { useLocale } from "./i18n";
import type { WorkspaceSummary } from "./types";

export function GraphManagement({
  graphs,
  active,
  busy,
  select,
  create,
  rename,
  remove,
  duplicate,
  apply,
  save,
  explainError,
  layoutOnly = false,
}: {
  graphs: WorkspaceSummary[];
  active: string | null;
  busy: boolean;
  select: (id: string | null) => unknown;
  create: (name: string) => Promise<unknown>;
  rename: (name: string) => Promise<unknown>;
  remove: (id: string | null) => Promise<unknown>;
  duplicate: (id: string | null) => Promise<unknown>;
  apply: () => unknown;
  save: () => unknown;
  explainError?: (error: unknown) => string;
  layoutOnly?: boolean;
}) {
  const { t } = useLocale();
  const current = graphs.find((g) => g.profile_id === active);
  return (
    <div className="graph-management">
      <div className="graph-selection-tools">
        <label className="configuration-picker graph-picker-label">
          <span>{t("currentProcessingGraph")}</span>
          <select
            aria-label={t("currentProcessingGraph")}
            value={active || ""}
            disabled={busy}
            onChange={(e) => select(e.target.value || null)}
          >
            {graphs.map((g) => (
              <option
                key={g.profile_id || "default"}
                value={g.profile_id || ""}
              >
                {g.name}
              </option>
            ))}
          </select>
        </label>
        <ConfigurationActions
          kind="graph"
          name={current?.name || ""}
          disabled={busy}
          create={create}
          rename={rename}
          items={graphs.map((g) => ({
            id: g.profile_id || "default",
            name: g.name,
            current: g.profile_id === active,
          }))}
          remove={(id) => remove(id === "default" ? null : id!)}
          duplicate={(id) => duplicate(id === "default" ? null : id)}
          explainError={explainError}
        />
      </div>
      <div className="graph-run-actions">
        <button
          className="secondary compact-button"
          disabled={busy}
          onClick={save}
          title={t(
            layoutOnly ? "saveLayoutHint" : "saveCurrentConfigurationHint",
          )}
        >
          <Save size={16} aria-hidden="true" />
          {t(layoutOnly ? "saveLayout" : "saveCurrentConfiguration")}
        </button>
        <button
          className="compact-button"
          disabled={busy}
          onClick={apply}
          title={t("validateAndApplyHint")}
        >
          <Check size={16} aria-hidden="true" />
          {t("validateAndApply")}
        </button>
      </div>
    </div>
  );
}
