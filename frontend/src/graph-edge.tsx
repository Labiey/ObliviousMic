import { useId, useLayoutEffect, useRef, useState } from "react";
import {
  BaseEdge,
  getBezierPath,
  type Edge,
  type EdgeProps,
} from "@xyflow/react";
import {
  ResamplingAnnotations,
  type ResamplingEdgeData,
} from "./resampling-edge";

const outlineWidth = 12;

function EdgeSelection({ path }: { path: string }) {
  const maskId = useId();
  const outline = useRef<SVGPathElement>(null);
  const [bounds, setBounds] =
    useState<Pick<DOMRect, "x" | "y" | "width" | "height">>();

  useLayoutEffect(() => {
    // Use padded path bounds so the mask also covers straight horizontal wires.
    const { x, y, width, height } = outline.current!.getBBox();
    const padding = outlineWidth / 2 + 1;
    setBounds({
      x: x - padding,
      y: y - padding,
      width: width + 2 * padding,
      height: height + 2 * padding,
    });
  }, [path]);

  return (
    <g aria-hidden="true" pointerEvents="none">
      <defs>
        <mask id={maskId} maskUnits="userSpaceOnUse" {...bounds}>
          {bounds && <rect {...bounds} fill="white" />}
          <path
            d={path}
            fill="none"
            stroke="black"
            strokeWidth={9}
            strokeLinecap="round"
          />
        </mask>
      </defs>
      <path
        ref={outline}
        className="graph-edge-selection"
        d={path}
        fill="none"
        strokeWidth={outlineWidth}
        strokeDasharray="5 5"
        mask={`url(#${maskId})`}
      />
    </g>
  );
}

export function GraphEdge({
  id,
  sourceX,
  sourceY,
  targetX,
  targetY,
  sourcePosition,
  targetPosition,
  style,
  selected,
  data,
  interactionWidth,
  markerStart,
  markerEnd,
}: EdgeProps<Edge<ResamplingEdgeData>>) {
  const [path, labelX, labelY] = getBezierPath({
    sourceX,
    sourceY,
    targetX,
    targetY,
    sourcePosition,
    targetPosition,
  });
  return (
    <>
      {selected && <EdgeSelection path={path} />}
      <BaseEdge
        id={id}
        path={path}
        style={style}
        interactionWidth={interactionWidth}
        markerStart={markerStart}
        markerEnd={markerEnd}
      />
      {data && (
        <ResamplingAnnotations
          path={path}
          labelX={labelX}
          labelY={labelY}
          stroke={style?.stroke}
          selected={selected}
          data={data}
        />
      )}
    </>
  );
}
