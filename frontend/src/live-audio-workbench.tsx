import { useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import {
  AudioLines,
  ChevronDown,
  Save,
  SlidersHorizontal,
  X,
  Zap,
} from "lucide-react";
import { api } from "./api";
import { useAssetOptions } from "./asset-options";
import { moduleName } from "./catalog-presentation";
import { Fields } from "./forms";
import type { Schema } from "./graph";
import { useLocale } from "./i18n";
import type { Asset, Metrics, Profile } from "./types";
import { MixerControl, mixerControl } from "./workbench-controls";
import {
  channelChanges,
  channelFromNode,
  chooseWorkbenchPreset,
  hasUnsavedWorkbenchChanges,
  invalidValue,
  rebaseParameterValues,
  sameValue,
  visibleHotSchema,
  type LiveNode,
  type WorkbenchChannel,
  type WorkbenchPreset,
  type WorkbenchSave,
  type WorkbenchSaved,
  type WorkbenchSnapshot,
} from "./workbench-parameters";
import "./live-audio-workbench.css";

function ChannelFields({
  channel,
  schema,
  profiles,
  assets,
  set,
  disabled,
}: {
  channel: WorkbenchChannel;
  schema: Schema;
  profiles: Profile[];
  assets: Asset[];
  set: (values: Record<string, unknown>) => void;
  disabled: boolean;
}) {
  const { node, values } = channel;
  const module = useRef({
    manifest: node,
    settings_schema: node.settings_schema,
    actions: [],
  });
  const assetOptions = useAssetOptions(
    module.current,
    String(values.profile_id || ""),
  );
  return (
    <Fields
      schema={schema}
      values={values}
      set={set}
      profiles={profiles}
      assets={assets}
      assetOptions={assetOptions}
      disabled={disabled}
      compact
      showPolicy={false}
    />
  );
}

type Props = {
  sessionId: string | null;
  graphId: string;
  graphName: string;
  metrics: Metrics | null;
  profiles: Profile[];
  assets: Asset[];
  save: (request: WorkbenchSave) => Promise<WorkbenchSaved>;
  explain: (error: string) => string;
};

type ChannelCard = {
  channel: WorkbenchChannel;
  schema: ReturnType<typeof visibleHotSchema>;
  span: number;
  canExpand: boolean;
};

type ChannelChange = {
  channel: WorkbenchChannel;
  change: Record<string, unknown>;
  preset?: WorkbenchPreset;
};

export function LiveAudioWorkbench({
  sessionId,
  graphId,
  graphName,
  metrics,
  profiles,
  assets,
  save,
  explain,
}: Props) {
  const { t, language } = useLocale();
  const [snapshot, setSnapshot] = useState<WorkbenchSnapshot | null>(null);
  const [channels, setChannels] = useState<WorkbenchChannel[]>([]);
  const [expanded, setExpanded] = useState<string | null>(null);
  const [columns, setColumns] = useState(1);
  const [open, setOpen] = useState(false);
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [confirmation, setConfirmation] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState<"apply" | "save" | null>(null);
  const modal = useRef<HTMLDialogElement>(null);
  const scroll = useRef<HTMLDivElement>(null);
  const detail = useRef<HTMLElement>(null);
  const title = useId();
  const controller = useRef<AbortController | null>(null);

  useEffect(() => () => controller.current?.abort(), []);
  useLayoutEffect(() => {
    const body = scroll.current;
    if (!open || !body) return;
    const observer = new ResizeObserver(([entry]) => {
      setColumns(
        Math.max(
          1,
          Math.min(8, Math.floor((entry.contentRect.width + 12) / 176)),
        ),
      );
    });
    observer.observe(body);
    return () => observer.disconnect();
  }, [open]);
  useLayoutEffect(() => {
    if (!open || !expanded || !scroll.current || !detail.current) return;
    const body = scroll.current;
    const pane = detail.current.getBoundingClientRect();
    const frame = body.getBoundingClientRect();
    const card = document
      .getElementById(title + "-" + expanded)
      ?.getBoundingClientRect();
    if (card && card.top < frame.top)
      body.scrollTop += card.top - frame.top - 8;
    else if (card && pane.top + 64 > frame.bottom)
      body.scrollTop += Math.min(
        pane.top + 64 - frame.bottom,
        card.top - frame.top,
      );
  }, [expanded, columns, open, title]);

  async function load() {
    controller.current?.abort();
    const request = new AbortController();
    controller.current = request;
    setLoading(true);
    setError("");
    try {
      const next: WorkbenchSnapshot = await api(
        "endpoint-devices/parameters",
        "GET",
        undefined,
        request.signal,
      );
      if (request.signal.aborted) return;
      if (next.session_id !== sessionId || next.graph_id !== graphId)
        throw new Error("live_workbench_session_changed");
      setChannels((current) =>
        next.nodes.map((node) =>
          channelFromNode(
            node,
            current.find((channel) => channel.node.id === node.id),
          ),
        ),
      );
      setSnapshot(next);
    } catch (failure) {
      if (!request.signal.aborted) setError(String(failure));
    } finally {
      if (!request.signal.aborted) setLoading(false);
    }
  }

  const revisions = new Map<string, number>(
    (metrics?.runtime.nodes ?? []).map(
      (node: { id: string; parameter_revision: number }) => [
        node.id,
        node.parameter_revision,
      ],
    ),
  );
  const waiting = (channel: WorkbenchChannel) =>
    channel.waiting &&
    (revisions.get(channel.node.id) ?? -1) < channel.revision;
  const pendingCount = channels.filter(waiting).length;
  const applyBatch: ChannelChange[] = channels
    .filter((channel) => !waiting(channel))
    .map((channel) => {
      const preset = channel.presetPending ? channel.preset : undefined;
      return {
        channel,
        preset,
        change: channelChanges(channel, preset?.settings ?? channel.applied),
      };
    })
    .filter(({ change, preset }) => preset || Object.keys(change).length > 0);
  const canSave = ({ node, preset }: WorkbenchChannel) => {
    if (!preset) return !!node.save_target;
    const selection = node.preset_selection;
    return (
      selection?.saved_id !== undefined &&
      selection.options.some(
        (table) =>
          table.switchable &&
          table.preset_id === preset.preset_id &&
          table.revision === preset.revision,
      )
    );
  };
  const saveBatch: ChannelChange[] = channels.flatMap((channel) => {
    if (!canSave(channel)) return [];
    const { node, preset } = channel;
    const target = node.save_target;
    const baseline =
      preset &&
      (target?.kind !== "preset" || target.preset_id !== preset.preset_id)
        ? preset.settings
        : channel.saved;
    const change = channelChanges(channel, baseline);
    return (preset && preset.preset_id !== node.preset_selection?.saved_id) ||
      Object.keys(change).length
      ? [{ channel, change, preset }]
      : [];
  });
  const hasTemporaryOnlyEdits = channels.some(
    (channel) =>
      !canSave(channel) && (channel.presetPending || channel.edited.size > 0),
  );
  const names = [
    ...new Set(
      saveBatch.flatMap(({ channel, preset, change }) => {
        if (!Object.keys(change).length) return [];
        const target = channel.node.save_target;
        return preset
          ? [preset.name]
          : target?.kind === "preset"
            ? [target.name]
            : [];
      }),
    ),
  ];
  const invalid = (batch: ChannelChange[]) =>
    batch.some(({ channel, change }) =>
      Object.entries(change).some(([key, value]) =>
        invalidValue(channel.node.settings_schema.properties![key], value),
      ),
    );
  const disabled = busy || loading || confirmation;
  const channelError = channels.some((channel) => channel.error);
  const applyInvalid = invalid(applyBatch);
  const saveInvalid = invalid(saveBatch);

  function edit(channel: WorkbenchChannel, values: Record<string, unknown>) {
    const edited = new Set(channel.edited);
    for (const key of Object.keys(
      channel.node.settings_schema.properties || {},
    )) {
      if (!sameValue(values[key], channel.values[key])) edited.add(key);
    }
    setChannels((current) =>
      current.map((entry) =>
        entry.node.id === channel.node.id
          ? { ...entry, values, edited, error: undefined }
          : entry,
      ),
    );
    setResult(null);
  }

  function selectPreset(channel: WorkbenchChannel, id: string) {
    const preset = channel.node.preset_selection?.options.find(
      (table) => table.preset_id === id && table.switchable,
    );
    if (!preset) return;
    setChannels((current) =>
      current.map((entry) =>
        entry.node.id === channel.node.id
          ? chooseWorkbenchPreset(entry, preset)
          : entry,
      ),
    );
    setResult(null);
  }

  async function applyChanges() {
    if (disabled || applyInvalid || !applyBatch.length) return;
    setBusy(true);
    setError("");
    setResult(null);
    const outcomes = await Promise.allSettled(
      applyBatch.map(({ channel, change, preset }) =>
        api(
          "nodes/" + encodeURIComponent(channel.node.id) + "/parameters",
          "PATCH",
          {
            change,
            expected_revision: channel.revision,
            session_id: sessionId,
            preset_id: preset?.preset_id,
            preset_revision: preset?.revision,
          },
        ),
      ),
    );
    setChannels((current) =>
      current.map((channel) => {
        const index = applyBatch.findIndex(
          (item) => item.channel.node.id === channel.node.id,
        );
        if (index < 0) return channel;
        const outcome = outcomes[index];
        if (outcome.status === "rejected")
          return { ...channel, error: String(outcome.reason) };
        const { change, preset } = applyBatch[index];
        return {
          ...channel,
          node:
            preset &&
            preset.preset_id === channel.node.preset_selection?.saved_id
              ? { ...channel.node, unsaved_secrets: [] }
              : channel.node,
          applied: { ...(preset?.settings ?? channel.applied), ...change },
          presetPending: false,
          revision: channel.revision + 1,
          waiting: true,
          error: undefined,
        };
      }),
    );
    if (outcomes.some(({ status }) => status === "fulfilled"))
      setResult("apply");
    setBusy(false);
  }

  async function saveChanges() {
    if (!snapshot || busy || saveInvalid || !saveBatch.length) return;
    setConfirmation(false);
    setBusy(true);
    setError("");
    setResult(null);
    try {
      const saved = await save({
        session_id: snapshot.session_id,
        configuration_revision: snapshot.configuration_revision,
        changes: saveBatch.map(({ channel, change, preset }) => ({
          node_id: channel.node.id,
          change,
          preset_id: preset?.preset_id,
          preset_revision:
            preset?.revision ??
            (channel.node.save_target?.kind === "preset"
              ? channel.node.save_target.revision
              : undefined),
        })),
      });
      setSnapshot({
        ...snapshot,
        configuration_revision: saved.configuration.revision,
      });
      setChannels((current) =>
        current.map((channel) => {
          const selection = channel.node.preset_selection;
          const node = saved.configuration.graph.nodes.find(
            (entry) => entry.id === channel.node.id,
          );
          const record = saved.saved_presets.find(
            (preset) => preset.preset_id === node?.preset_id,
          );
          const change = saveBatch.find(
            (entry) => entry.channel.node.id === channel.node.id,
          )?.change;
          const saveTarget =
            record &&
            (channel.preset?.preset_id === record.preset_id ||
              channel.node.save_target?.kind === "graph" ||
              (channel.node.save_target?.kind === "preset" &&
                channel.node.save_target.preset_id === record.preset_id))
              ? {
                  kind: "preset" as const,
                  preset_id: record.preset_id,
                  name: record.name,
                  revision: record.revision,
                }
              : channel.node.save_target;
          const updatePreset = (preset: WorkbenchPreset) => {
            const updated = saved.saved_presets.find(
              (entry) => entry.preset_id === preset.preset_id,
            );
            return updated
              ? {
                  ...preset,
                  name: updated.name,
                  revision: updated.revision,
                  settings: { ...preset.settings, ...updated.settings },
                }
              : preset;
          };
          const preset = channel.preset && updatePreset(channel.preset);
          return {
            ...channel,
            preset,
            values:
              channel.presetPending && preset && channel.preset
                ? rebaseParameterValues(
                    channel.values,
                    channel.preset.settings,
                    preset.settings,
                  )
                : channel.values,
            saved: { ...channel.saved, ...record?.settings, ...change },
            node: {
              ...channel.node,
              save_target: saveTarget,
              unsaved_secrets:
                saved.unsaved_secrets?.[channel.node.id] ??
                channel.node.unsaved_secrets,
              preset_selection: selection && {
                ...selection,
                options: selection.options.map(updatePreset),
                saved_id:
                  selection.saved_id === undefined
                    ? undefined
                    : (node?.preset_id ?? null),
              },
            },
          };
        }),
      );
      setResult("save");
    } catch (failure) {
      setError(String(failure));
    } finally {
      setBusy(false);
    }
  }

  function closeDetails(id: string) {
    setExpanded(null);
    document
      .getElementById(title + "-" + id + "-toggle")
      ?.focus({ preventScroll: true });
  }
  function channelName(node: LiveNode) {
    return (
      moduleName(
        node.module_id,
        language,
        node.display_names ?? undefined,
        node.name ?? undefined,
      ) + (node.id.match(/_\d+$/)?.[0] ?? "")
    );
  }
  function renderChannel({ channel, schema, span }: ChannelCard) {
    const { node, values } = channel;
    const presetSelection = node.preset_selection;
    const presetId =
      channel.preset?.preset_id ?? presetSelection?.running_id ?? "";
    const id = title + "-" + node.id;
    const entries = Object.entries(schema.properties);
    const quick = entries.filter(([, prop]) => mixerControl(prop));
    const controls = quick.flatMap(([key, property]) => {
      const kind = mixerControl(property);
      return kind === "knob" || kind === "fader"
        ? [{ key, property, kind }]
        : [];
    });
    const selected = expanded === node.id && quick.length > 0;
    const targetName =
      node.save_target?.kind === "preset"
        ? node.save_target.name
        : t(
            node.save_target
              ? "workbenchGraphTarget"
              : "workbenchTemporaryOnly",
          );
    const quickFields = Object.fromEntries(
      quick.filter(([, prop]) => mixerControl(prop) === "field"),
    );
    const detailsToggle = quick.length > 0 && (
      <button
        type="button"
        className="secondary mixer-expand"
        id={id + "-toggle"}
        aria-expanded={selected}
        aria-controls={selected ? id + "-fields" : undefined}
        onClick={() =>
          selected ? closeDetails(node.id) : setExpanded(node.id)
        }
      >
        {t("workbenchAllFields", { count: entries.length })}{" "}
        <ChevronDown size={12} aria-hidden="true" />
      </button>
    );
    const fields = (fieldSchema: Schema) => (
      <ChannelFields
        schema={fieldSchema}
        channel={channel}
        profiles={profiles}
        assets={assets}
        set={(next) => edit(channel, next)}
        disabled={disabled}
      />
    );
    return (
      <article
        id={id}
        key={node.id}
        className={"mixer-strip" + (selected ? " mixer-selected" : "")}
        style={{ gridColumn: `span ${span}` }}
      >
        {hasUnsavedWorkbenchChanges(channel) && (
          <span
            className="mixer-unsaved-dot"
            role="img"
            aria-label={t("workbenchUnsaved")}
            title={t("workbenchUnsaved")}
          />
        )}
        <h4 title={node.id}>
          <AudioLines size={14} aria-hidden="true" /> {channelName(node)}
        </h4>
        {presetSelection ? (
          <label className="mixer-preset-picker">
            <span>{t("selectParameterTable")}</span>
            <select
              value={presetId}
              disabled={
                disabled ||
                !presetSelection.options.some((table) => table.switchable)
              }
              onChange={(event) =>
                selectPreset(channel, event.currentTarget.value)
              }
            >
              {!presetSelection.options.some(
                (table) => table.preset_id === presetId,
              ) && (
                <option value={presetId} disabled>
                  {channel.preset?.name ?? t("workbenchCurrentParameters")}
                </option>
              )}
              {presetSelection.options.map((table) => (
                <option
                  key={table.preset_id}
                  value={table.preset_id}
                  disabled={!table.switchable}
                >
                  {table.name}
                  {!table.switchable &&
                    ` · ${t(table.compatible ? "workbenchPresetNeedsApply" : "presetIncompatibleShort")}`}
                </option>
              ))}
            </select>
          </label>
        ) : (
          <small
            className="mixer-target"
            title={node.save_target ? targetName : t("workbenchNoSaveTarget")}
          >
            {targetName}
          </small>
        )}
        <div className="mixer-strip-body">
          {quick.length ? (
            <>
              {controls.length > 0 && (
                <div className="mixer-control-bank">
                  {controls.map(({ key, property, kind }, index) => (
                    <MixerControl
                      key={key}
                      name={key}
                      property={property}
                      kind={kind}
                      value={values[key]}
                      disabled={disabled}
                      change={(value) =>
                        edit(channel, { ...values, [key]: value })
                      }
                      detailsToggle={
                        index === controls.length - 1
                          ? detailsToggle
                          : undefined
                      }
                    />
                  ))}
                </div>
              )}
              {Object.keys(quickFields).length > 0 &&
                fields({ ...schema, properties: quickFields })}
            </>
          ) : entries.length ? (
            fields(schema)
          ) : (
            <p className="muted">{t("workbenchNoVisible")}</p>
          )}
        </div>
        {controls.length === 0 && detailsToggle}
        {channel.error && (
          <small role="alert" className="error">
            {explain(channel.error)}
          </small>
        )}
        {waiting(channel) && (
          <small className="mixer-pending">{t("workbenchPending")}</small>
        )}
      </article>
    );
  }
  function renderGroup(group: WorkbenchChannel["node"]["group"]) {
    const items = channels.filter(({ node }) => node.group === group);
    if (!items.length) return null;
    const rows: ChannelCard[][] = [[]];
    let occupied = 0;
    for (const channel of items) {
      const schema = visibleHotSchema(channel);
      const properties = Object.values(schema.properties);
      const quickCount = properties.filter(mixerControl).length;
      const visibleCount = quickCount || properties.length;
      const span = Math.min(
        columns,
        3,
        Math.max(1, Math.ceil(visibleCount / 5)),
      );
      if (occupied + span > columns) {
        rows.push([]);
        occupied = 0;
      }
      rows.at(-1)!.push({ channel, schema, span, canExpand: quickCount > 0 });
      occupied += span;
    }
    return (
      <section key={group} className="mixer-section">
        <h3>{t(group === "audio" ? "workbenchAudio" : "workbenchSpeech")}</h3>
        <div
          className="mixer-bank"
          style={{
            gridTemplateColumns: "repeat(" + columns + ", minmax(0, 1fr))",
          }}
        >
          {rows.flatMap((row) => {
            const strips = row.map(renderChannel);
            const selected = row.find(
              ({ channel, canExpand }) =>
                canExpand && channel.node.id === expanded,
            );
            if (!selected) return strips;
            const { channel: detailChannel, schema } = selected;
            const { node } = detailChannel;
            return [
              ...strips,
              <section
                className="mixer-details mixer-selected"
                ref={detail}
                key={node.id + "-fields"}
                id={title + "-" + node.id + "-fields"}
              >
                <header>
                  <h4>
                    {channelName(node)} · {t("workbenchParameters")}
                  </h4>
                  <button
                    className="icon secondary"
                    aria-label={t("closeConfigurationDialog")}
                    onClick={() => closeDetails(node.id)}
                  >
                    <X size={14} aria-hidden="true" />
                  </button>
                </header>
                <ChannelFields
                  channel={detailChannel}
                  schema={schema}
                  profiles={profiles}
                  assets={assets}
                  disabled={disabled}
                  set={(values) => edit(detailChannel, values)}
                />
              </section>,
            ];
          })}
        </div>
      </section>
    );
  }

  return (
    <>
      <button
        type="button"
        className="secondary compact-button"
        disabled={!sessionId}
        title={!sessionId ? t("workbenchStartFirst") : undefined}
        onClick={() => {
          modal.current?.showModal();
          setOpen(true);
          void load();
        }}
      >
        <SlidersHorizontal size={16} aria-hidden="true" /> {t("workbenchTitle")}
      </button>
      <dialog
        ref={modal}
        className="audio-workbench"
        aria-labelledby={title}
        onCancel={(event) => {
          if (busy) event.preventDefault();
        }}
        onClose={() => {
          controller.current?.abort();
          setOpen(false);
          setLoading(false);
          setConfirmation(false);
          setSnapshot(null);
          setChannels([]);
          setExpanded(null);
          setError("");
          setResult(null);
        }}
      >
        <header className="mixer-header">
          <div>
            <h2 id={title}>
              <SlidersHorizontal size={20} aria-hidden="true" />{" "}
              {t("workbenchTitle")}
            </h2>
            <span className="mixer-session">
              <i aria-hidden="true" /> {graphName} · {t("running")}
            </span>
          </div>
          <button
            type="button"
            className="icon secondary"
            autoFocus
            disabled={busy}
            aria-label={t("closeConfigurationDialog")}
            onClick={() => modal.current?.close()}
          >
            <X size={18} aria-hidden="true" />
          </button>
        </header>
        <div className="mixer-scroll" ref={scroll}>
          {loading && <p role="status">{t("loading")}</p>}
          {!loading && snapshot && !channels.length && (
            <p>{t("workbenchEmpty")}</p>
          )}
          {renderGroup("audio")}
          {renderGroup("speech")}
        </div>
        <footer className="mixer-footer">
          {confirmation && (
            <div className="mixer-confirmation">
              <p>
                {t("workbenchConfirmPreset", {
                  names: new Intl.ListFormat(language).format(names),
                })}
              </p>
              <button
                type="button"
                className="secondary"
                onClick={() => setConfirmation(false)}
              >
                {t("cancel")}
              </button>
              <button type="button" onClick={() => void saveChanges()}>
                {t("workbenchSave")}
              </button>
            </div>
          )}
          <div className="mixer-feedback">
            <small>
              {t("workbenchCounts", {
                apply: applyBatch.length,
                save: saveBatch.length,
              })}
            </small>
            {error && (
              <small role="alert" className="error">
                {explain(error)}
              </small>
            )}
            {!error && hasTemporaryOnlyEdits && (
              <small>{t("workbenchNoSaveTarget")}</small>
            )}
            {!error && (applyInvalid || saveInvalid) && (
              <small role="alert" className="error">
                {t("workbenchInvalidValues")}
              </small>
            )}
            {!error && !channelError && result && (
              <small role="status">
                {t(
                  result === "save"
                    ? "workbenchSaved"
                    : pendingCount
                      ? "workbenchPending"
                      : "workbenchApplied",
                )}
              </small>
            )}
            {(error || channelError) && !loading && (
              <button
                className="text"
                type="button"
                disabled={disabled}
                onClick={() => void load()}
              >
                {t("workbenchReload")}
              </button>
            )}
          </div>
          <div className="mixer-actions">
            <button
              type="button"
              disabled={disabled || !applyBatch.length || applyInvalid}
              onClick={() => void applyChanges()}
            >
              <Zap size={15} aria-hidden="true" /> {t("workbenchApply")}
            </button>
            <button
              type="button"
              className="secondary"
              disabled={disabled || !saveBatch.length || saveInvalid}
              onClick={() =>
                names.length ? setConfirmation(true) : void saveChanges()
              }
            >
              <Save size={15} aria-hidden="true" /> {t("workbenchSave")}
            </button>
          </div>
        </footer>
      </dialog>
    </>
  );
}
