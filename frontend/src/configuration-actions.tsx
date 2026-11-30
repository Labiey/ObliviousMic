import { useEffect, useId, useRef, useState } from "react";
import { Copy, FolderCog, Pencil, Plus, Trash2, X } from "lucide-react";
import { useLocale } from "./i18n";

type Item = { id: string; name: string; current?: boolean };
type Operation = "create" | "rename" | "manage" | "delete";

/** The same focused create/rename/delete flow is used for tables and graphs. */
export function ConfigurationActions({
  kind,
  name,
  disabled = false,
  deleteBlocked,
  items,
  create,
  rename,
  remove,
  duplicate,
  explainError = String,
}: {
  kind: "table" | "graph" | "archive" | "clip";
  name: string;
  disabled?: boolean;
  deleteBlocked?: string;
  items?: Item[];
  create: (name: string) => Promise<unknown>;
  rename: (name: string) => Promise<unknown>;
  remove?: (id?: string) => Promise<unknown>;
  duplicate?: (id: string) => Promise<unknown>;
  explainError?: (error: unknown) => string;
}) {
  const { t } = useLocale();
  const [operation, setOperation] = useState<Operation | null>(null);
  const [draft, setDraft] = useState("");
  const [target, setTarget] = useState<Item | null>(null);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const dialog = useRef<HTMLDialogElement>(null);
  const opener = useRef<HTMLElement | null>(null);
  const titleId = useId(),
    descriptionId = useId();
  const keys =
    kind === "clip"
      ? {
          create: "soundboardNew",
          rename: "soundboardRename",
          delete: "soundboardDelete",
          name: "soundboardName",
          createHint: "soundboardNewHint",
          deleteHint: "soundboardDeleteHint",
        }
      : kind === "table"
        ? {
            create: "newParameterTable",
            rename: "renameParameterTableTitle",
            delete: "deleteParameterTable",
            name: "parameterTableName",
            createHint: "newParameterTableHint",
            deleteHint: "deleteParameterTableHint",
          }
        : kind === "archive"
          ? {
              create: "newModelArchive",
              rename: "renameModelArchive",
              delete: "deleteModelArchive",
              name: "modelArchiveName",
              createHint: "newModelArchiveHint",
              deleteHint: "deleteModelArchiveHint",
            }
          : {
              create: "newProcessingGraph",
              rename: "renameProcessingGraph",
              delete: "deleteGraphTitle",
              name: "processingGraphName",
              createHint: "newProcessingGraphHint",
              deleteHint: "deleteGraphHint",
            };
  function open(next: Operation) {
    opener.current = document.activeElement as HTMLElement | null;
    setDraft(next === "rename" ? name : "");
    setTarget(null);
    setError("");
    setOperation(next);
  }
  function dismiss() {
    dialog.current?.close();
    setOperation(null);
    if (opener.current?.isConnected) opener.current.focus();
  }
  function close() {
    if (!pending) dismiss();
  }
  useEffect(() => {
    if (!operation) return;
    const element = dialog.current!;
    if (!element.open) element.showModal();
    const input = element.querySelector<HTMLInputElement>("input");
    if (input) {
      input.focus();
      input.select();
    } else element.querySelector<HTMLButtonElement>("[data-cancel]")?.focus();
    return () => element.close();
  }, [operation]);
  async function confirm() {
    setPending(true);
    setError("");
    try {
      if (operation === "create") await create(draft.trim());
      else if (operation === "rename") await rename(draft.trim());
      else if (operation === "delete") await remove?.(target?.id);
      if (operation === "delete" && items) setOperation("manage");
      else dismiss();
    } catch (e) {
      setError(explainError(e));
    } finally {
      setPending(false);
    }
  }
  async function copyItem(item: Item) {
    setPending(true);
    setError("");
    try {
      await duplicate?.(item.id);
    } catch (e) {
      setError(explainError(e));
    } finally {
      setPending(false);
    }
  }
  const naming = operation === "create" || operation === "rename";
  const title =
    operation === "manage"
      ? t("manageGraphs")
      : operation
        ? t(keys[operation])
        : "";
  const description =
    operation === "create"
      ? t(keys.createHint)
      : operation === "rename"
        ? t("renameConfigurationHint", { name })
        : operation === "delete"
          ? t(keys.deleteHint, { name: target?.name || name })
          : t("manageGraphsHint");
  return (
    <div className="configuration-actions">
      <button
        type="button"
        className="secondary compact-button"
        disabled={disabled}
        aria-label={t(keys.create)}
        onClick={() => open("create")}
      >
        <Plus size={15} aria-hidden="true" />
        {t("newConfiguration")}
      </button>
      <button
        type="button"
        className="text compact-button"
        disabled={disabled || !name}
        aria-label={t(keys.rename)}
        onClick={() => open("rename")}
      >
        <Pencil size={14} aria-hidden="true" />
        {t("rename")}
      </button>
      {items ? (
        <button
          type="button"
          className="text compact-button"
          disabled={disabled}
          onClick={() => open("manage")}
        >
          <FolderCog size={15} aria-hidden="true" />
          {t("manageGraphs")}
        </button>
      ) : remove ? (
        <button
          type="button"
          className="text danger compact-button"
          disabled={disabled || !!deleteBlocked}
          title={deleteBlocked ? t(deleteBlocked) : undefined}
          aria-label={t(keys.delete)}
          onClick={() => open("delete")}
        >
          <Trash2 size={14} aria-hidden="true" />
          {t("deleteConfiguration")}
        </button>
      ) : null}
      {operation && (
        <dialog
          ref={dialog}
          className="configuration-dialog"
          aria-labelledby={titleId}
          aria-describedby={descriptionId}
          onCancel={(e) => {
            e.preventDefault();
            close();
          }}
        >
          <form
            onSubmit={(e) => {
              e.preventDefault();
              confirm();
            }}
          >
            <div className="configuration-dialog-heading">
              <h3 id={titleId}>{title}</h3>
              <button
                type="button"
                className="text dialog-close"
                aria-label={t("closeConfigurationDialog")}
                disabled={pending}
                onClick={close}
              >
                <X size={19} />
              </button>
            </div>
            <p id={descriptionId} className="muted">
              {description}
            </p>
            {naming && (
              <label className="configuration-name-field">
                {t(keys.name)}
                <input
                  required
                  maxLength={128}
                  value={draft}
                  disabled={pending}
                  placeholder={t(
                    operation === "create"
                      ? "configurationNameExample"
                      : keys.name,
                  )}
                  onChange={(e) => setDraft(e.target.value)}
                />
              </label>
            )}
            {operation === "manage" && (
              <ul className="configuration-list">
                {items?.map((item) => (
                  <li key={item.id}>
                    <div>
                      <strong>{item.name}</strong>
                      {item.current && (
                        <span className="pill">{t("currentGraphBadge")}</span>
                      )}
                    </div>
                    <div className="configuration-list-actions">
                      {duplicate && (
                        <button
                          type="button"
                          className="text compact-button"
                          disabled={pending || disabled}
                          aria-label={t("copyNamedGraph", { name: item.name })}
                          title={t("copyGraphHint")}
                          onClick={() => void copyItem(item)}
                        >
                          <Copy size={15} aria-hidden="true" />
                          {t("copyConfiguration")}
                        </button>
                      )}
                      <button
                        type="button"
                        className="text danger compact-button"
                        disabled={item.current || pending}
                        aria-label={t("deleteNamedGraph", { name: item.name })}
                        title={
                          item.current
                            ? t("cannotDeleteActiveGraph")
                            : undefined
                        }
                        onClick={() => {
                          setTarget(item);
                          setError("");
                          setOperation("delete");
                        }}
                      >
                        <Trash2 size={15} aria-hidden="true" />
                        {t("deleteConfiguration")}
                      </button>
                    </div>
                  </li>
                ))}
              </ul>
            )}
            {error && (
              <p role="alert" className="error">
                {error}
              </p>
            )}
            <div className="configuration-dialog-footer">
              <button
                data-cancel
                type="button"
                className="secondary"
                disabled={pending}
                onClick={close}
              >
                {t(operation === "manage" ? "closeManager" : "cancel")}
              </button>
              {operation !== "manage" && (
                <button
                  type="submit"
                  className={
                    operation === "delete" ? "danger confirm-delete" : ""
                  }
                  disabled={
                    pending ||
                    (naming &&
                      (!draft.trim() ||
                        (operation === "rename" && draft.trim() === name)))
                  }
                >
                  {t(
                    pending
                      ? "submitting"
                      : operation === "create"
                        ? "createConfiguration"
                        : operation === "rename"
                          ? "confirmRename"
                          : "confirmDelete",
                  )}
                </button>
              )}
            </div>
          </form>
        </dialog>
      )}
    </div>
  );
}
