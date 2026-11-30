import { useEffect, useState } from "react";
import { useLocale } from "./i18n";

export function volumeGainDb(value: number): number {
  return value === 0 ? -Infinity : 20 * 1.67 * Math.log10(value);
}

export function VolumeControl({
  value,
  maximum = 10,
  change,
}: {
  value: unknown;
  maximum?: number;
  change: (value: unknown) => void;
}) {
  const { t } = useLocale();
  const number = Number(value);
  const valid =
    value !== "" && Number.isFinite(number) && number >= 0 && number <= maximum;
  const [draft, setDraft] = useState(valid ? number.toFixed(2) : String(value));
  useEffect(() => {
    setDraft((previous) =>
      previous !== "" && Number(previous) === number
        ? previous
        : valid
          ? number.toFixed(2)
          : String(value),
    );
  }, [value, number, valid]);
  const db = valid ? volumeGainDb(number) : NaN;
  return (
    <div className="volume-control">
      <input
        type="range"
        min={0}
        max={maximum}
        step={0.01}
        aria-label={t("parameterVolume")}
        value={valid ? number : 0}
        onChange={(e) => change(Number(e.target.value))}
      />
      <input
        type="number"
        min={0}
        max={maximum}
        step={0.01}
        aria-label={t("volumeExact")}
        aria-invalid={!valid || undefined}
        value={draft}
        onChange={(e) => {
          setDraft(e.target.value);
          change(e.target.value === "" ? "" : Number(e.target.value));
        }}
        onBlur={() => {
          if (valid) {
            setDraft(number.toFixed(2));
            change(Number(number.toFixed(2)));
          }
        }}
      />
      <output aria-label={t("volumeActualGain")}>
        {t("volumeActualGain")}:{" "}
        {db === -Infinity
          ? "−∞"
          : Number.isFinite(db)
            ? `${db > 0 ? "+" : ""}${db.toFixed(2)}`
            : "—"}{" "}
        dB
      </output>
    </div>
  );
}
