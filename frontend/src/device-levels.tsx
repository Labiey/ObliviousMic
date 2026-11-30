import { useEffect, useRef, useState } from "react";
import { useLocale } from "./i18n";
import type { DeviceSelection, Routes } from "./types";

export type ChannelLevel = {
  peak_dbfs: number | null;
  rms_dbfs: number | null;
  clipped: boolean;
};
export type StreamLevel = {
  name?: string;
  id: string;
  direction: "input" | "output";
  device: DeviceSelection;
  active: boolean;
  channels: ChannelLevel[];
};
export type AudioLevels = {
  named: boolean;
  state: string;
  streams: StreamLevel[];
};
export const levelPercent = (db: number | null) =>
  db === null || !Number.isFinite(db)
    ? 0
    : Math.max(0, Math.min(100, ((db + 60) / 60) * 100));
export const levelText = (db: number | null) =>
  db === null || !Number.isFinite(db) ? "−∞" : db.toFixed(1);

export function DeviceLevels({
  devices,
  routes,
  named = false,
}: {
  devices: Record<string, any>[];
  routes: Routes;
  named?: boolean;
}) {
  const { t } = useLocale();
  const [data, setData] = useState<AudioLevels | null>(null);
  const [expired, setExpired] = useState(true);
  const received = useRef(0);
  useEffect(() => {
    const update = (event: Event) => {
      received.current = performance.now();
      setData((event as CustomEvent<AudioLevels>).detail);
      setExpired(false);
    };
    window.addEventListener("obmic-audio-levels", update);
    const timer = window.setInterval(() => {
      if (performance.now() - received.current > 600) setExpired(true);
    }, 250);
    return () => {
      window.removeEventListener("obmic-audio-levels", update);
      window.clearInterval(timer);
    };
  }, []);
  const running = !expired && data?.state === "running";
  const streams: StreamLevel[] =
    data?.named === named && data?.streams.length && (running || named)
      ? data.streams
      : named
        ? []
        : (["input", "output"] as const).map((direction) => ({
            id: direction,
            direction,
            device: routes[`${direction}_device`],
            active: false,
            channels: Array.from(
              {
                length:
                  direction === "input"
                    ? routes.channels
                    : routes.output_channels,
              },
              () => ({ peak_dbfs: null, rms_dbfs: null, clipped: false }),
            ),
          }));
  return (
    <section className="device-levels" aria-label={t("deviceLevels")}>
      <h4>{t("deviceLevels")}</h4>
      <p className="level-hint">
        {t(running ? "deviceLevelsHint" : "deviceLevelsStopped")}
      </p>
      <div className="level-streams">
        {streams.map((stream) => {
          const active = running && stream.active;
          const name =
            stream.name ||
            (stream.device === null
              ? t("systemDefault")
              : devices.find((d) => d.id === stream.device)?.name ||
                `${t("levelDevice")} #${stream.device}`);
          return (
            <div
              className={"level-stream " + (active ? "" : "inactive")}
              key={stream.direction + stream.id}
            >
              <div className="level-heading">
                <strong>
                  {t(
                    stream.direction === "input"
                      ? "inputDevice"
                      : "outputDevice",
                  )}
                  {named ? ` · ${stream.id}` : ""}
                </strong>
                <small>{name}</small>
              </div>
              {stream.channels.map((channel, index) => {
                const peak = active ? channel.peak_dbfs : null;
                const rms = active ? channel.rms_dbfs : null;
                return (
                  <div className="level-channel" key={index}>
                    <span>CH {index + 1}</span>
                    <div
                      className="level-track"
                      role="meter"
                      aria-label={`${name} CH ${index + 1}`}
                      aria-valuemin={-60}
                      aria-valuemax={0}
                      aria-valuenow={levelPercent(peak) * 0.6 - 60}
                      aria-valuetext={`${t("levelPeak")} ${levelText(peak)} dBFS`}
                    >
                      <div
                        className="level-fill"
                        style={{ width: `${levelPercent(rms)}%` }}
                      />
                      <i
                        className="level-peak"
                        style={{
                          left: `${levelPercent(peak)}%`,
                          opacity: peak === null ? 0 : 1,
                        }}
                      />
                    </div>
                    <span className="level-value">
                      {levelText(peak)} <small>dBFS</small>
                    </span>
                    {active && channel.clipped && (
                      <span className="level-clip">{t("levelClip")}</span>
                    )}
                    <small className="level-rms">
                      RMS {levelText(rms)} dBFS
                    </small>
                  </div>
                );
              })}
              <div className="level-scale" aria-hidden="true">
                <span>−60</span>
                <span>−40</span>
                <span>−20</span>
                <span>0 dBFS</span>
              </div>
            </div>
          );
        })}
      </div>
    </section>
  );
}
