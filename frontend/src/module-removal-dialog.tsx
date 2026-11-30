import { useEffect, useId, useRef, useState } from "react";
import { X } from "lucide-react";
import { api } from "./api";
import { moduleLabel } from "./catalog-presentation";
import { useLocale } from "./i18n";
import { moduleErrorKey } from "./module-errors";
import type { Graph, Module } from "./graph";
import type { ModuleRemovalPreview } from "./module-removal";

export function ModuleRemovalDialog({
  module,
  graph,
  remove,
  close,
}: {
  module: Module;
  graph: Graph;
  remove: (confirmation: string) => Promise<unknown>;
  close: () => void;
}) {
  const { t, language } = useLocale();
  const dialog = useRef<HTMLDialogElement>(null);
  const title = useId(),
    description = useId();
  const [preview, setPreview] = useState<ModuleRemovalPreview | null>(null);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const [reload, setReload] = useState(0);
  const moduleId = module.manifest.module_id;
  useEffect(() => {
    const opener = document.activeElement as HTMLElement | null;
    dialog.current!.showModal();
    dialog.current!.querySelector<HTMLButtonElement>("[data-cancel]")?.focus();
    return () => {
      dialog.current?.close();
      if (opener?.isConnected) opener.focus();
    };
  }, []);
  useEffect(() => {
    const controller = new AbortController();
    setPreview(null);
    api(
      `modules/${moduleId}/removal-preview`,
      "GET",
      undefined,
      controller.signal,
    )
      .then((value) => {
        if (!controller.signal.aborted) setPreview(value);
      })
      .catch((e) => {
        if (!controller.signal.aborted)
          setError(
            t(
              moduleErrorKey(String(e).replace(/^Error: /, "")) ||
                "moduleRemovalFailed",
            ),
          );
      });
    return () => controller.abort();
  }, [moduleId, reload]);
  async function confirm() {
    if (!preview || pending) return;
    setPending(true);
    setError("");
    try {
      await remove(preview.confirmation);
      close();
    } catch (e) {
      const code = String(e).replace(/^Error: /, "");
      setError(t(moduleErrorKey(code) || "moduleRemovalFailed"));
      if (code === "module_removal_changed") setReload((n) => n + 1);
    } finally {
      setPending(false);
    }
  }
  return (
    <dialog
      ref={dialog}
      className="configuration-dialog"
      aria-labelledby={title}
      aria-describedby={description}
      onCancel={(e) => {
        e.preventDefault();
        if (!pending) close();
      }}
    >
      <form
        onSubmit={(e) => {
          e.preventDefault();
          confirm();
        }}
      >
        <div className="configuration-dialog-heading">
          <h3 id={title}>
            {t("removeModule")} · {moduleLabel(module, language)}
          </h3>
          <button
            type="button"
            className="text dialog-close"
            disabled={pending}
            aria-label={t("closeConfigurationDialog")}
            onClick={close}
          >
            <X size={19} />
          </button>
        </div>
        <p id={description}>
          {t(
            graph.nodes.some((n) => n.type === moduleId)
              ? "moduleRemovalCurrentGraph"
              : "moduleRemovalConfirm",
          )}
        </p>
        <p className="muted">{t("moduleRemovalDataWarning")}</p>
        {preview ? (
          <>
            <p>
              {t("moduleRemovalVersions", {
                versions: preview.versions.map((v) => `v${v}`).join("、"),
              })}
            </p>
            {preview.graphs.length > 0 && (
              <div>
                <strong>{t("moduleRemovalGraphs")}</strong>
                <ul>
                  {preview.graphs.map((g) => (
                    <li key={g.profile_id || "default"}>
                      {g.name} ·{" "}
                      {t(
                        g.main_invalidated
                          ? "moduleRemovalMainInvalidated"
                          : "moduleRemovalPreviewCleaned",
                      )}
                    </li>
                  ))}
                </ul>
              </div>
            )}
            {preview.retained_shared_assets > 0 && (
              <p className="muted">
                {t("moduleRemovalShared", {
                  count: preview.retained_shared_assets,
                })}
              </p>
            )}
          </>
        ) : (
          !error && <p className="muted">{t("moduleRemovalChecking")}</p>
        )}
        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
        <div className="configuration-dialog-footer">
          <button
            type="button"
            className="secondary"
            data-cancel
            disabled={pending}
            onClick={close}
          >
            {t("cancel")}
          </button>
          <button
            type="submit"
            className="danger confirm-delete"
            disabled={pending || !preview}
          >
            {t("moduleRemovalContinue")}
          </button>
        </div>
      </form>
    </dialog>
  );
}
