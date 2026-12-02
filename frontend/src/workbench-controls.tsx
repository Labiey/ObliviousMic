import { useRef, type CSSProperties, type ReactNode } from "react";
import { useLocale } from "./i18n";
import { parameterLabel } from "./forms";
import type { Property } from "./graph";
import { invalidValue } from "./workbench-parameters";

export function mixerControl(property: Property) {
  const control = property.workbench_control;
  if (control === "field") return control;
  if (
    (control === "knob" || control === "fader") &&
    !property.enum &&
    Number.isFinite(property.minimum) &&
    Number.isFinite(property.maximum) &&
    property.minimum! < property.maximum!
  )
    return control;
  return null;
}

export function MixerControl({
  name,
  property,
  kind,
  value,
  change,
  disabled,
  detailsToggle,
}: {
  name: string;
  property: Property;
  kind: "fader" | "knob";
  value: unknown;
  change: (value: number | string) => void;
  disabled: boolean;
  detailsToggle?: ReactNode;
}) {
  const { t } = useLocale();
  const label = parameterLabel(name, property, t);
  const min = property.minimum!;
  const max = property.maximum!;
  const range = max - min;
  const step =
    property.multipleOf ??
    property.ui_step ??
    (property.type === "integer" ? 1 : range / 100);
  const current =
    typeof value === "number" && Number.isFinite(value)
      ? Math.min(max, Math.max(min, value))
      : min;
  const level = (current - min) / range;
  const drag = useRef<{ x: number; value: number } | null>(null);
  const style = {
    "--mixer-level": level * 100 + "%",
    "--mixer-arc": level * 270 + "deg",
    "--mixer-angle": level * 270 - 135 + "deg",
  } as CSSProperties;
  return (
    <div className={"mixer-control mixer-" + kind}>
      <span>{label}</span>
      <div className="mixer-control-track" style={style}>
        <div className="mixer-control-face" aria-hidden="true" />
        <input
          type="range"
          aria-label={label}
          aria-valuetext={[value ?? current, property.unit]
            .filter((part) => part !== undefined)
            .join(" ")}
          aria-orientation={kind === "fader" ? "vertical" : "horizontal"}
          min={min}
          max={max}
          step={step}
          value={current}
          disabled={disabled}
          onChange={(event) => change(Number(event.currentTarget.value))}
          onPointerDown={(event) => {
            if (kind !== "knob" || !event.isPrimary || event.button !== 0)
              return;
            event.preventDefault();
            event.currentTarget.focus();
            event.currentTarget.setPointerCapture(event.pointerId);
            drag.current = { x: event.clientX, value: current };
          }}
          onPointerMove={(event) => {
            if (
              !drag.current ||
              !event.currentTarget.hasPointerCapture(event.pointerId)
            )
              return;
            const delta = event.clientX - drag.current.x;
            if (!delta) {
              if (value !== drag.current.value) change(drag.current.value);
              return;
            }
            const raw = drag.current.value + (delta * range) / 200;
            const origin = property.multipleOf ? 0 : min;
            const snapped = origin + Math.round((raw - origin) / step) * step;
            change(
              Math.min(max, Math.max(min, Number(snapped.toPrecision(12)))),
            );
          }}
          onLostPointerCapture={() => {
            drag.current = null;
          }}
        />
      </div>
      {property.unit && (
        <small className="mixer-control-unit">{property.unit}</small>
      )}
      <div className="mixer-control-value">
        <input
          aria-label={t("workbenchExactValue", { label })}
          type="number"
          min={min}
          max={max}
          step={
            property.multipleOf ?? (property.type === "integer" ? 1 : "any")
          }
          value={String(value ?? "")}
          aria-invalid={invalidValue(property, value) || undefined}
          disabled={disabled}
          onChange={(event) =>
            change(
              event.currentTarget.value === ""
                ? ""
                : Number(event.currentTarget.value),
            )
          }
        />
        {detailsToggle}
      </div>
    </div>
  );
}
