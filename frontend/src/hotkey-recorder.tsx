import { useEffect, useId, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Keyboard, X } from "lucide-react";
import { useLocale } from "./i18n";
import { NativeHotkeySession } from "./native-hotkey-session";
import { moduleErrorKey } from "./module-errors";

export function HotkeyRecorder({
  value,
  change,
  label,
  hint,
}: {
  value: string;
  change: (value: string) => void;
  label?: string;
  hint?: string;
}) {
  const { t } = useLocale();
  const title = label || t("recordOverlayHotkey");
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState(value);
  const [error, setError] = useState("");
  const [state, setState] = useState("starting");
  const [cycle, setCycle] = useState(0);
  const session = useRef<NativeHotkeySession | null>(null);
  const dialog = useRef<HTMLDialogElement>(null);
  const capture = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const titleId = useId(),
    hintId = useId();
  function close() {
    dialog.current?.close();
    setOpen(false);
    trigger.current?.focus();
  }
  useEffect(() => {
    if (!open) return;
    const element = dialog.current!;
    element.showModal();
    capture.current?.focus();
    setState("starting");
    setError("");
    let sequence = 0;
    const native = new NativeHotkeySession(
      (result) => {
        setState(result.state);
        if (result.state === "cancelled") {
          close();
          return;
        }
        if (result.sequence > sequence) {
          sequence = result.sequence;
          setDraft(result.shortcut);
          setError(result.error ? t("hotkeyUnsupported") : "");
        }
      },
      (failure) => {
        setState("failed");
        const code = String(failure).replace(/^Error: /, "");
        setError(t(moduleErrorKey(code) || "nativeHotkeyUnavailable"));
      },
    );
    session.current = native;
    void native.start();
    const pause = () => {
      native.stop();
      setState("blurred");
    };
    const hidden = () => {
      if (document.hidden) pause();
    };
    window.addEventListener("blur", pause);
    document.addEventListener("visibilitychange", hidden);
    const record = (event: KeyboardEvent) => {
      event.stopPropagation();
      const modified =
        event.ctrlKey || event.altKey || event.shiftKey || event.metaKey;
      if (
        event.key === "Tab" &&
        !event.ctrlKey &&
        !event.altKey &&
        !event.metaKey
      )
        return;
      if (
        event.target instanceof HTMLButtonElement &&
        !modified &&
        ["Enter", " "].includes(event.key)
      )
        return;
      event.preventDefault();
      if (event.key === "Escape") {
        close();
        return;
      }
    };
    window.addEventListener("keydown", record, true);
    return () => {
      window.removeEventListener("keydown", record, true);
      native.stop();
      window.removeEventListener("blur", pause);
      document.removeEventListener("visibilitychange", hidden);
      session.current = null;
      element.close();
    };
  }, [open, cycle]);
  return (
    <>
      <button
        type="button"
        ref={trigger}
        className="secondary hotkey-trigger"
        aria-label={title}
        aria-haspopup="dialog"
        onClick={() => {
          setDraft(value);
          setError("");
          setOpen(true);
        }}
      >
        <Keyboard size={17} aria-hidden="true" />
        <span>{value || t("hotkeyUnset")}</span>
        <small>{t("recordHotkey")}</small>
      </button>
      {open &&
        createPortal(
          <dialog
            ref={dialog}
            className="configuration-dialog hotkey-dialog"
            aria-labelledby={titleId}
            aria-describedby={hintId}
            onCancel={(event) => {
              event.preventDefault();
              close();
            }}
          >
            <div className="configuration-dialog-heading">
              <h3 id={titleId}>{title}</h3>
              <button
                type="button"
                className="text dialog-close"
                aria-label={t("closeConfigurationDialog")}
                onClick={close}
              >
                <X size={19} />
              </button>
            </div>
            <p id={hintId} className="muted">
              {t("hotkeyRecordHint")}
            </p>
            <div
              ref={capture}
              tabIndex={0}
              className="hotkey-capture"
              aria-label={t("hotkeyRecordArea")}
            >
              <Keyboard size={25} aria-hidden="true" />
              <output aria-live="polite">{draft || t("hotkeyUnset")}</output>
              <span role="status">
                {t(
                  state === "recording"
                    ? "nativeHotkeyListening"
                    : state === "starting"
                      ? "nativeHotkeyStarting"
                      : "nativeHotkeyStopped",
                )}
              </span>
            </div>
            {!["starting", "recording"].includes(state) && (
              <button
                type="button"
                className="secondary"
                onClick={() => setCycle((value) => value + 1)}
              >
                {t("nativeHotkeyRetry")}
              </button>
            )}
            {error && (
              <p role="alert" className="error">
                {error}
              </p>
            )}
            <p className="muted">{hint || t("hotkeyResetHint")}</p>
            <div className="configuration-dialog-footer">
              <button
                type="button"
                className="secondary hotkey-reset"
                disabled={state === "starting" || state === "failed"}
                onClick={() => {
                  void session.current?.reset();
                  capture.current?.focus();
                }}
              >
                {t("resetHotkey")}
              </button>
              <button type="button" className="secondary" onClick={close}>
                {t("cancel")}
              </button>
              <button
                type="button"
                disabled={!!error || state === "starting"}
                onClick={() => {
                  change(draft);
                  close();
                }}
              >
                {t("save")}
              </button>
            </div>
          </dialog>,
          document.body,
        )}
    </>
  );
}
