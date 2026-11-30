import { AudioLines, CircleArrowUp } from "lucide-react";
import {
  Handle,
  Position,
  useUpdateNodeInternals,
  type NodeProps,
  type Node,
} from "@xyflow/react";
import type { Port } from "./graph";
import type { VisibleInput } from "./graph-view";
import { useContext, useEffect } from "react";
import { PortContext } from "./port-context";
import { samePort, type Endpoint } from "./ports";
import { useLocale } from "./i18n";
import { sampleRateLabel, type GraphFormats } from "./graph-formats";
export function CardNode({
  id,
  data,
  selected,
}: NodeProps<
  Node<{
    label: string;
    type: string;
    inputs: VisibleInput[];
    outputs: Port[];
    version?: string;
    upgradeVersion?: string;
    audioFormats?: GraphFormats["nodes"][string];
  }>
>) {
  const connection = useContext(PortContext);
  const { language, t } = useLocale();
  const instanceSuffix = id.match(/_\d+$/)?.[0];
  const upgradeHint = data.upgradeVersion
    ? t("nodeUpdateAvailable", { version: data.upgradeVersion })
    : undefined;
  const updateNodeInternals = useUpdateNodeInternals();
  const portLayout = JSON.stringify([
    data.inputs.map((port) => port.id),
    data.outputs.map((port) => port.id),
    data.audioFormats,
  ]);
  useEffect(() => {
    updateNodeInternals(id);
  }, [id, data.label, portLayout, updateNodeInternals]);
  function handle(port: string, direction: "input" | "output") {
    const endpoint: Endpoint = { node: id, port, direction };
    const hovered = connection.hover && samePort(connection.hover, endpoint);
    const chosen = connection.pending && samePort(connection.pending, endpoint);
    return (
      <Handle
        type={direction === "input" ? "target" : "source"}
        position={direction === "input" ? Position.Left : Position.Right}
        id={port}
        isConnectable={false}
        data-obmic-port={`${id}.${port}`}
        data-direction={direction}
        role="button"
        tabIndex={0}
        aria-label={`${id}.${port} ${direction}`}
        aria-disabled={Boolean(
          connection.pending && !chosen && !connection.available(endpoint),
        )}
        className={`nodrag nopan ${hovered ? "port-snapped" : ""} ${chosen ? "port-chosen" : ""} ${connection.pending && !connection.available(endpoint) && !chosen ? "port-incompatible" : ""}`}
        onClick={(e) => {
          e.stopPropagation();
          connection.pick(endpoint);
        }}
        onKeyDown={(e) => {
          if (e.key === "Enter" || e.key === " ") {
            e.preventDefault();
            e.stopPropagation();
            connection.pick(endpoint);
          }
        }}
      />
    );
  }
  function audioRate(port: string, direction: "inputs" | "outputs") {
    const format = data.audioFormats?.[direction][port];
    if (data.audioFormats && !format) return null;
    return (
      <span className="port-sample-rate">
        {format ? sampleRateLabel(format.sample_rate) : "— kHz"}
      </span>
    );
  }
  function metadataHint(port: Port) {
    if (port.kind !== "metadata") return undefined;
    if (port.metadata_schema) return port.metadata_schema;
    if (data.type.startsWith("core.metadata_")) return undefined;
    return t("legacyMetadataPort");
  }
  return (
    <div className={"module-node " + (selected ? "selected" : "")}>
      <div className="node-title">
        <AudioLines size={15} />
        <span className="node-name">
          {data.label}
          {instanceSuffix}
        </span>
        <span className="node-version" title={upgradeHint}>
          {upgradeHint && (
            <CircleArrowUp size={12} role="img" aria-label={upgradeHint} />
          )}
          {data.version || "I/O"}
        </span>
      </div>
      <div className="port-columns">
        <div>
          {data.inputs.map((p) => (
            <div
              className={"port " + p.kind}
              key={p.id}
              title={metadataHint(p)}
            >
              {handle(p.id, "input")}
              {p.spare ? (
                t("mergeSpareInput")
              ) : (
                <>
                  {p.id}
                  {p.kind === "audio" && audioRate(p.id, "inputs")}
                  <em>
                    {p.optional
                      ? language === "en"
                        ? "optional"
                        : "可选"
                      : p.kind}
                  </em>
                </>
              )}
            </div>
          ))}
        </div>
        <div>
          {data.outputs.map((p) => (
            <div
              className={"port right " + p.kind}
              key={p.id}
              title={metadataHint(p)}
            >
              {p.id}
              {p.kind === "audio" && audioRate(p.id, "outputs")}
              {handle(p.id, "output")}
              <em>{p.kind}</em>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
