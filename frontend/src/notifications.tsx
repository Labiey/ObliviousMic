import { useEffect } from "react";
import { CircleAlert, Info, TriangleAlert, X } from "lucide-react";
import { useLocale } from "./i18n";

export type Notification = {
  id: number;
  kind: "notice" | "warning" | "error";
  message: string;
  detail?: string;
  at?: string;
  persistent: boolean;
};

function NotificationBubble({
  notification,
  text,
  dismiss,
}: {
  notification: Notification;
  text: string;
  dismiss: (id: number) => void;
}) {
  const { t, language } = useLocale();
  const { id, kind, persistent, at } = notification;
  useEffect(() => {
    if (persistent) return;
    const timer = window.setTimeout(() => dismiss(id), 8000);
    return () => window.clearTimeout(timer);
  }, [dismiss, id, persistent]);
  const error = kind === "error";
  const Icon = error ? CircleAlert : kind === "warning" ? TriangleAlert : Info;
  return (
    <div className={`notification-bubble ${kind}`}>
      <Icon size={16} aria-hidden="true" />
      <div role={error ? "alert" : "status"}>
        {text}
        {at && (
          <time dateTime={at}>
            {new Date(at).toLocaleString(language, {
              year: "numeric",
              month: "2-digit",
              day: "2-digit",
              hour: "2-digit",
              minute: "2-digit",
              second: "2-digit",
              fractionalSecondDigits: 3,
              hourCycle: "h23",
            })}
          </time>
        )}
      </div>
      <button
        type="button"
        className="text"
        aria-label={t(error ? "closeError" : "closeNotice")}
        onClick={() => dismiss(id)}
      >
        <X size={15} aria-hidden="true" />
      </button>
    </div>
  );
}

export function NotificationStack({
  notifications,
  explain,
  dismiss,
}: {
  notifications: Notification[];
  explain: (message: string) => string;
  dismiss: (id: number) => void;
}) {
  if (!notifications.length) return null;
  return (
    <div className="notification-stack" data-ui="notifications">
      {notifications.map((notification) => (
        <NotificationBubble
          key={notification.id}
          notification={notification}
          text={
            notification.detail
              ? `${explain(notification.message)} ${explain(notification.detail)}`
              : explain(notification.message)
          }
          dismiss={dismiss}
        />
      ))}
    </div>
  );
}
