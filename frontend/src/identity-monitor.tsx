import { useEffect, useState } from "react";
import { useLocale } from "./i18n";

type Signal = {
  score?: number;
  veto?: number;
  mixture_energy_db?: number;
  age_seconds?: number | null;
};
type Gate = {
  opened?: boolean;
  confidence?: number | null;
  veto?: number;
  reason?: string;
  open_threshold?: number;
  close_threshold?: number;
  waiting_frames?: number;
  onset_protection_ms?: number;
  age_seconds?: number | null;
};
export type IdentityTelemetry = {
  state: string;
  revision: number;
  epoch: number;
  nodes: { id: string; module_id: string; observation?: Signal; gate?: Gate }[];
  edges: { from: string; to: string }[];
};
export const confidenceValue = (value: unknown): number | null =>
  typeof value === "number" &&
  Number.isFinite(value) &&
  value >= -1 &&
  value <= 1
    ? value
    : null;
const valueText = (value: unknown) => confidenceValue(value)?.toFixed(3) ?? "—";
const width = (value: unknown) =>
  Math.max(0, confidenceValue(value) ?? 0) * 100;

export function IdentityMonitor() {
  const [data, setData] = useState<IdentityTelemetry | null>(null);
  useEffect(() => {
    let received = 0;
    const update = (event: Event) => {
      received = performance.now();
      setData((event as CustomEvent<IdentityTelemetry>).detail);
    };
    const expire = window.setInterval(() => {
      if (performance.now() - received > 700) setData(null);
    }, 250);
    window.addEventListener("obmic-identity-monitor", update);
    return () => {
      window.clearInterval(expire);
      window.removeEventListener("obmic-identity-monitor", update);
    };
  }, []);
  return <IdentityMonitorView data={data} />;
}

export function IdentityMonitorView({
  data,
}: {
  data: IdentityTelemetry | null;
}) {
  const { t } = useLocale();
  const cameras =
    data?.nodes.filter((n) => n.module_id === "org.obliviousmic.campplus") ||
    [];
  const running = data?.state === "running";
  return (
    <section className="identity-monitor" aria-label={t("identityConfidence")}>
      <h4>{t("identityConfidence")}</h4>
      <p className="level-hint">{t("identityConfidenceHint")}</p>
      {!running && <p className="muted">{t("identityStopped")}</p>}
      {running && !cameras.length && (
        <p className="muted">{t("identityNotInGraph")}</p>
      )}
      <div className="identity-cards">
        {cameras.map((camera) => {
          const signal = camera.observation;
          const fresh =
            running && signal?.age_seconds != null && signal.age_seconds <= 1;
          const raw = fresh ? signal.score : null;
          const identity = camera.gate;
          const identityFresh =
            fresh && identity?.age_seconds != null && identity.age_seconds <= 1;
          const targets = new Set(
            data?.edges.filter((e) => e.from === camera.id).map((e) => e.to),
          );
          const gates =
            data?.nodes.filter(
              (n) => n.module_id === "core.gate" && targets.has(n.id),
            ) || [];
          return (
            <article className="identity-card" key={camera.id}>
              <div className="level-heading">
                <strong>{camera.id}</strong>
                <small>main</small>
              </div>
              <div className="identity-raw">
                <span>{t("identityRawScore")}</span>
                <strong>{valueText(raw)}</strong>
                <small>
                  {t("identityEnergy")}{" "}
                  {fresh && Number.isFinite(signal?.mixture_energy_db)
                    ? signal?.mixture_energy_db?.toFixed(1)
                    : "—"}{" "}
                  dBFS
                </small>
              </div>
              {!fresh && running && (
                <p className="muted">{t("identityWaiting")}</p>
              )}
              {!gates.length && <p className="muted">{t("identityNoGate")}</p>}
              {(gates.length
                ? gates
                : [{ id: camera.id, gate: undefined }]
              ).map(({ id, gate }) => {
                const gateFresh =
                  running && gate?.age_seconds != null && gate.age_seconds <= 1;
                const confidence = identityFresh ? identity?.confidence : null;
                const reason =
                  gateFresh &&
                  [
                    "control_timeout",
                    "decision_timeout",
                    "onset_buffering",
                  ].includes(gate?.reason || "")
                    ? gate?.reason || "waiting"
                    : identityFresh
                      ? identity?.reason || "waiting"
                      : "waiting";
                const stateFresh = gate ? gateFresh : identityFresh;
                const opened = gate ? gate.opened : identity?.opened;
                const reasonKeys: Record<string, string> = {
                  waiting: "identityWaiting",
                  open: "identityGateOpen",
                  low_confidence: "identityLowConfidence",
                  veto: "identityVeto",
                  silence: "identitySilence",
                  decision_timeout: "identityTimeout",
                  control_timeout: "identityControlTimeout",
                  onset_buffering: "identityOnsetBuffering",
                  manual_open: "identityManualOpen",
                  manual_closed: "identityManualClosed",
                  attack: "identityAttack",
                };
                return (
                  <div className="identity-gate" key={id}>
                    <div className="identity-reading">
                      <span>
                        {camera.id} · {t("identitySmoothed")}
                      </span>
                      <strong>{valueText(confidence)}</strong>
                      <span
                        className={`pill ${stateFresh && opened ? "identity-open" : ""}`}
                      >
                        {gate && `${id} · `}
                        {t(
                          !stateFresh
                            ? "identityNoReading"
                            : gate
                              ? opened
                                ? "identityGateOpen"
                                : "identityGateClosed"
                              : opened
                                ? "identityDecisionTrue"
                                : "identityDecisionFalse",
                        )}
                      </span>
                    </div>
                    <div
                      className="identity-track"
                      role="meter"
                      aria-label={`${camera.id} / ${id}`}
                      aria-valuemin={-1}
                      aria-valuemax={1}
                      aria-valuenow={confidenceValue(confidence) ?? 0}
                      aria-valuetext={valueText(confidence)}
                    >
                      <div
                        className="identity-fill"
                        style={{ width: `${width(confidence)}%` }}
                      />
                      {[
                        identity?.close_threshold,
                        identity?.open_threshold,
                      ].map(
                        (mark, i) =>
                          confidenceValue(mark) != null && (
                            <i
                              key={i}
                              className={`identity-threshold ${i ? "open" : "close"}`}
                              style={{ left: `${width(mark)}%` }}
                            />
                          ),
                      )}
                    </div>
                    <div className="identity-threshold-labels">
                      <small>
                        {t("identityCloseThreshold")}{" "}
                        {valueText(identity?.close_threshold)}
                      </small>
                      <small>
                        {t("identityOpenThreshold")}{" "}
                        {valueText(identity?.open_threshold)}
                      </small>
                    </div>
                    <p className="identity-reason">
                      {t(reasonKeys[reason] || "identityWaiting")}
                      {identityFresh && identity?.veto != null
                        ? ` · ${t("identityVetoScore")} ${valueText(identity.veto)}`
                        : ""}
                    </p>
                    {gateFresh && gate?.onset_protection_ms != null && (
                      <small>
                        {t("identityOnsetBuffer", {
                          ms: gate.onset_protection_ms,
                          buffered: ((gate.waiting_frames ?? 0) / 16).toFixed(
                            0,
                          ),
                        })}
                      </small>
                    )}
                  </div>
                );
              })}
            </article>
          );
        })}
      </div>
    </section>
  );
}
