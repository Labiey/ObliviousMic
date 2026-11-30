import { useLayoutEffect, useRef, useState, type CSSProperties } from "react";
import { EdgeLabelRenderer, useViewport } from "@xyflow/react";
import { resamplingMarkers } from "./resampling-markers";
import { useLocale } from "./i18n";

export type ResamplingEdgeData = {
  inputRate: number;
  outputRate: number;
  label: string;
};
type Marker = { x: number; y: number; angle: number };

export function ResamplingAnnotations({
  path,
  labelX,
  labelY,
  stroke,
  selected,
  data,
}: {
  path: string;
  labelX: number;
  labelY: number;
  stroke?: CSSProperties["stroke"];
  selected?: boolean;
  data: ResamplingEdgeData;
}) {
  const measure = useRef<SVGPathElement>(null);
  const [markers, setMarkers] = useState<Marker[]>([]);
  const { zoom } = useViewport();
  const { t } = useLocale();
  useLayoutEffect(() => {
    const curve = measure.current!;
    const length = curve.getTotalLength();
    setMarkers(
      resamplingMarkers(length, data.inputRate, data.outputRate).map(
        (distance) => {
          const point = curve.getPointAtLength(distance);
          const before = curve.getPointAtLength(distance - 1);
          const after = curve.getPointAtLength(distance + 1);
          return {
            x: point.x,
            y: point.y,
            angle:
              (Math.atan2(after.y - before.y, after.x - before.x) * 180) /
              Math.PI,
          };
        },
      ),
    );
  }, [path, data.inputRate, data.outputRate]);
  return (
    <>
      <path
        ref={measure}
        d={path}
        fill="none"
        stroke="none"
        pointerEvents="none"
        aria-hidden="true"
      />
      <g
        className="resampling-arrows"
        stroke={stroke}
        aria-hidden="true"
        pointerEvents="none"
      >
        {markers.map((marker, i) => (
          <path
            key={i}
            d="M-3 -3 L0 0 L-3 3"
            transform={`translate(${marker.x} ${marker.y}) rotate(${marker.angle})`}
          />
        ))}
      </g>
      {selected && (
        <EdgeLabelRenderer>
          <div
            className="resampling-label-anchor"
            style={{ transform: `translate(${labelX}px, ${labelY}px)` }}
          >
            <div
              className="resampling-label"
              style={{ transform: `scale(${1 / zoom}) translate(-50%, -50%)` }}
            >
              <strong>{data.label}</strong>
              <span>{t("graphAutoResampling")}</span>
            </div>
          </div>
        </EdgeLabelRenderer>
      )}
    </>
  );
}
