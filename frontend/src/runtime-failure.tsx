import { deviceErrorKey } from "./device-errors";
import { useLocale } from "./i18n";

type Failure = {
  at: string;
  reason: string;
  node_id?: string;
  endpoint?: string;
  port?: string;
};

export function RuntimeFailure({
  failure,
  error,
}: {
  failure?: Failure;
  error: string;
}) {
  const { t, language } = useLocale();
  const reason = failure?.reason || error;
  const message = t(deviceErrorKey(reason) || reason);
  if (!failure) return <>{message}</>;
  const location = [failure.node_id || failure.endpoint, failure.port]
    .filter(Boolean)
    .join(".");
  const at = new Date(failure.at);
  const time = Number.isNaN(at.getTime())
    ? failure.at
    : at.toLocaleString(language, {
        year: "numeric",
        month: "2-digit",
        day: "2-digit",
        hour: "2-digit",
        minute: "2-digit",
        second: "2-digit",
        fractionalSecondDigits: 3,
      });
  return (
    <>
      {message}
      <small>
        {" · "}
        {location && `${t("runtimeFailureLocation", { location })} · `}
        {t("runtimeFailureTime", { time })}
      </small>
    </>
  );
}
