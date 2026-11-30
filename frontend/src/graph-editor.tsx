import { useState, useRef, useEffect, useLayoutEffect } from "react";
import {
  ReactFlow,
  Background,
  Controls,
  Panel,
  applyNodeChanges,
  applyEdgeChanges,
  type Node,
  type Edge,
  type ReactFlowInstance,
} from "@xyflow/react";
import { Workflow, Plus, Settings2, X } from "lucide-react";
import { CardNode } from "./graph-node";
import { reconcileNodes, graphWithPositions } from "./graph-view";
import {
  ports,
  endpointOptions,
  type Graph,
  type Module,
  type Kind,
} from "./graph";
import { useLocale } from "./i18n";
import { useTheme } from "./themes";
import { PortContext } from "./port-context";
import { moduleLabel } from "./catalog-presentation";
import { resamplingLabel, type GraphFormats } from "./graph-formats";
import { useGraphFormats } from "./use-graph-formats";
import { GraphEdge } from "./graph-edge";
import type { Routes } from "./types";
import {
  address,
  samePort,
  compatible,
  connectionPair,
  nearestPort,
  type Endpoint,
  type LocatedPort,
} from "./ports";
const nodeTypes = { module: CardNode };
const edgeTypes = { default: GraphEdge, resampling: GraphEdge };
const colors: Record<Kind, string> = {
  audio: "var(--om-edge-audio, #69dec3)",
  metadata: "var(--om-edge-metadata, #b69dff)",
  control: "var(--om-edge-control, #e6b96b)",
};
function edgesFor(
  g: Graph,
  modules: Module[],
  old: Edge[],
  formats: GraphFormats | null,
): Edge[] {
  return g.edges.map((e) => {
    const [source, sourceHandle] = e.from.split("."),
      [target, targetHandle] = e.to.split(".");
    const id = e.from + "->" + e.to;
    const kind =
      ports(
        g.nodes.find((n) => n.id === source)!,
        modules,
        "outputs",
      ).find((p) => p.id === sourceHandle)?.kind || "audio";
    const label = resamplingLabel(formats, e.from, e.to);
    const format = formats?.edges.find(
      (f) => f.from === e.from && f.to === e.to,
    );
    return {
      id,
      source,
      sourceHandle,
      target,
      targetHandle,
      selected: old.find((v) => v.id === id)?.selected,
      style: { stroke: colors[kind], strokeWidth: 2 },
      type: label ? "resampling" : "default",
      interactionWidth: 24,
      data:
        label && format
          ? {
              inputRate: format.input_rate,
              outputRate: format.output_rate,
              label,
            }
          : undefined,
    };
  });
}
export function GraphEditor({
  graph,
  modules,
  latestVersions,
  selected,
  select,
  change,
  commitDrag,
  add,
  addEndpoint,
  controls,
  status,
  sessionActionsRef,
  quickParametersRef,
  routes,
  preferApplied,
  formatRevision,
}: {
  graph: Graph;
  modules: Module[];
  latestVersions: ReadonlyMap<string, string>;
  selected: string | null;
  select: (id: string | null) => void;
  change: (g: Graph, record?: boolean) => void;
  commitDrag: (before: Graph) => void;
  add: (m: Module) => void;
  addEndpoint: (type: string) => void;
  controls?: import("react").ReactNode;
  status?: import("react").ReactNode;
  sessionActionsRef?: import("react").Ref<HTMLDivElement>;
  quickParametersRef: import("react").Ref<HTMLDivElement>;
  routes: Routes;
  preferApplied: boolean;
  formatRevision: string;
}) {
  const { language, t } = useLocale();
  const formats = useGraphFormats(graph, routes, preferApplied, formatRevision);
  const theme = useTheme();
  const layout = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const element = layout.current!;
    // Budget from the document position, so scrolling never resizes the graph.
    const measure = () => {
      const top = Math.ceil(
        element.getBoundingClientRect().top + window.scrollY,
      );
      element.style.setProperty("--graph-top", `${top}px`);
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(element.parentElement!);
    window.addEventListener("resize", measure);
    return () => {
      observer.disconnect();
      window.removeEventListener("resize", measure);
    };
  }, []);
  const [nodes, setNodes] = useState<Node[]>(() =>
    reconcileNodes(
      [],
      graph,
      modules,
      selected,
      true,
      false,
      formats,
      latestVersions,
      language,
    ),
  );
  const [edges, setEdges] = useState<Edge[]>(() =>
    edgesFor(graph, modules, [], formats),
  );
  const [pending, setPending] = useState<Endpoint | null>(null),
    [hover, setHover] = useState<Endpoint | null>(null);
  const [pointer, setPointer] = useState<{ x: number; y: number } | null>(null);
  const [quickNodeId, setQuickNodeId] = useState<string | null>(null);
  const parameterNode = graph.nodes.find(
    (node) => node.id === selected && node.id === quickNodeId,
  );
  const container = useRef<HTMLDivElement>(null),
    flow = useRef<ReactFlowInstance | null>(null),
    drag = useRef<Graph | null>(null);
  const selection = useRef(selected);
  const live = useRef({ graph, nodes, edges, pending, modules });
  live.current = { graph, nodes, edges, pending, modules };
  useEffect(() => {
    const selectOnly = selection.current !== selected;
    selection.current = selected;
    setNodes((current) =>
      reconcileNodes(
        current,
        graph,
        modules,
        selected,
        selectOnly,
        !!drag.current,
        formats,
        latestVersions,
        language,
      ),
    );
    setEdges((current) => edgesFor(graph, modules, current, formats));
    if (pending && !graph.nodes.some((n) => n.id === pending.node)) {
      setPending(null);
      setHover(null);
    }
  }, [graph, modules, selected, formats, latestVersions, language]);
  function selectFromCanvas(id: string | null) {
    // React Flow has already applied click/multi-selection to the canvas.
    selection.current = id;
    setQuickNodeId(id);
    select(id);
  }
  function locations(): LocatedPort[] {
    return [
      ...(container.current?.querySelectorAll<HTMLElement>(
        "[data-obmic-port]",
      ) || []),
    ].map((el) => {
      const rect = el.getBoundingClientRect();
      const [node, port] = el.dataset.obmicPort!.split(".");
      return {
        endpoint: {
          node,
          port,
          direction: el.dataset.direction as Endpoint["direction"],
        },
        x: rect.left + rect.width / 2,
        y: rect.top + rect.height / 2,
      };
    });
  }
  function pick(endpoint: Endpoint) {
    const start = live.current.pending;
    if (start) {
      if (samePort(start, endpoint)) {
        setPending(null);
        setHover(null);
        return;
      }
      if (
        !compatible(start, endpoint, live.current.graph, live.current.modules)
      )
        return;
      const pair = connectionPair(start, endpoint)!;
      change({
        ...live.current.graph,
        edges: [...live.current.graph.edges, pair],
      });
      setPending(null);
      setHover(null);
    } else {
      setPending(endpoint);
      const point = locations().find((p) => samePort(p.endpoint, endpoint));
      if (point) setPointer({ x: point.x, y: point.y });
    }
  }
  useEffect(() => {
    let timer: ReturnType<typeof setTimeout>;
    const resize = () => {
      clearTimeout(timer);
      timer = setTimeout(() => flow.current?.fitView({ padding: 0.15 }), 100);
    };
    window.addEventListener("resize", resize);
    return () => {
      clearTimeout(timer);
      window.removeEventListener("resize", resize);
    };
  }, []);
  useEffect(() => {
    const keys = (e: KeyboardEvent) => {
      if (
        document.querySelector("dialog[open]") ||
        (e.target as HTMLElement)?.closest(
          "input,textarea,select,[contenteditable=true]",
        )
      )
        return;
      if (e.key === "Escape") {
        setPending(null);
        setHover(null);
      }
      if (e.key === "Delete" || e.key === "Backspace") {
        const current = live.current;
        const removed = new Set(
          current.nodes.filter((n) => n.selected).map((n) => n.id),
        );
        const selectedEdges = new Set(
          current.edges.filter((v) => v.selected).map((v) => v.id),
        );
        if (!removed.size && !selectedEdges.size) return;
        e.preventDefault();
        change({
          ...current.graph,
          nodes: current.graph.nodes.filter((n) => !removed.has(n.id)),
          edges: current.graph.edges.filter(
            (v) =>
              !removed.has(v.from.split(".")[0]) &&
              !removed.has(v.to.split(".")[0]) &&
              !selectedEdges.has(v.from + "->" + v.to),
          ),
        });
        if (selected && removed.has(selected)) select(null);
      }
    };
    window.addEventListener("keydown", keys);
    return () => window.removeEventListener("keydown", keys);
  }, [change, selected, select]);
  const rect = container.current?.getBoundingClientRect();
  const anchor =
    pending && locations().find((p) => samePort(p.endpoint, pending));
  const snap = hover && locations().find((p) => samePort(p.endpoint, hover));
  const end = snap || pointer;
  return (
    <div className="graph-layout" ref={layout} data-ui="graph-editor">
      <section className="panel canvas-panel">
        <div className="graph-panel-header">
          {controls || (
            <strong className="graph-fallback-title">
              <Workflow size={16} />
              {graph.graph_id}
            </strong>
          )}
          <div className="graph-header-meta">
            {status || <span className="pill">preview</span>}
            <div className="legend">
              <span
                className="graph-format-scope"
                title={t("graphFormatsHint")}
              >
                {t(
                  formats
                    ? formats.scope === "applied"
                      ? "graphFormatsApplied"
                      : "graphFormatsPreview"
                    : "graphFormatsPending",
                )}
              </span>
              {Object.entries(colors).map(([kind, color]) => (
                <span key={kind}>
                  <i style={{ background: color }} />
                  {kind}
                </span>
              ))}
            </div>
          </div>
        </div>
        <div
          ref={container}
          data-ui="graph-canvas"
          className={"canvas " + (pending ? "cad-wiring" : "")}
          onPointerMove={(e) => {
            if (
              !live.current.pending ||
              (e.target as Element).closest(".node-parameters-popup")
            )
              return;
            const near = (e.target as Element).closest(".node-title")
              ? null
              : nearestPort(
                  e.clientX,
                  e.clientY,
                  locations(),
                  live.current.pending,
                  live.current.graph,
                  modules,
                );
            setHover(near?.endpoint || null);
            setPointer({ x: e.clientX, y: e.clientY });
          }}
          onClickCapture={(e) => {
            // Keep node titles selectable even when a zoomed-out port is nearby.
            if (
              (e.target as Element).closest(
                ".react-flow__controls, .node-title, .node-parameters-popup",
              ) ||
              (!live.current.pending &&
                (e.target as HTMLElement).closest(".react-flow__edge"))
            )
              return;
            const near = nearestPort(
              e.clientX,
              e.clientY,
              locations(),
              live.current.pending,
              live.current.graph,
              modules,
            );
            if (near) {
              e.stopPropagation();
              pick(near.endpoint);
            }
          }}
          onKeyDown={(e) => {
            const target = e.target as HTMLElement;
            if (!target.matches(".react-flow__node")) return;
            if (e.key === "Enter" || e.key === " ") {
              e.preventDefault();
              selectFromCanvas(target.dataset.id!);
            } else if (e.key === "Escape") {
              selectFromCanvas(null);
            }
          }}
        >
          <PortContext.Provider
            value={{
              pending,
              hover,
              available: (e) =>
                !pending || compatible(pending, e, graph, modules),
              pick,
            }}
          >
            <ReactFlow
              nodes={nodes}
              edges={edges}
              nodeTypes={nodeTypes}
              edgeTypes={edgeTypes}
              onInit={(instance) => {
                flow.current = instance;
              }}
              onNodesChange={(changes) => {
                const updated = applyNodeChanges(changes, live.current.nodes);
                live.current.nodes = updated;
                setNodes(updated);
                if (!drag.current && changes.some((c) => c.type === "position"))
                  change(
                    graphWithPositions(live.current.graph, updated),
                    false,
                  );
              }}
              onEdgesChange={(changes) =>
                setEdges((current) => applyEdgeChanges(changes, current))
              }
              onNodeClick={(_, n) => selectFromCanvas(n.id)}
              onEdgeClick={() => selectFromCanvas(null)}
              onPaneClick={() => {
                if (pending) setQuickNodeId(null);
                else selectFromCanvas(null);
              }}
              onNodeDragStart={() => {
                drag.current = structuredClone(live.current.graph);
              }}
              onNodeDragStop={() => {
                const before = drag.current;
                if (before) {
                  change(
                    graphWithPositions(live.current.graph, live.current.nodes),
                    false,
                  );
                  commitDrag(before);
                }
                drag.current = null;
              }}
              deleteKeyCode={null}
              nodesConnectable={false}
              nodeDragThreshold={4}
              fitView
              minZoom={0.1}
              maxZoom={2}
              colorMode={theme.mode}
              proOptions={{ hideAttribution: true }}
            >
              <Background
                color="var(--om-graph-grid, var(--om-border, #273834))"
                gap={22}
              />
              <Controls />
              <Panel position="bottom-right" className="graph-counts">
                {t("graphCounts", {
                  nodes: graph.nodes.length,
                  edges: graph.edges.length,
                })}
              </Panel>
            </ReactFlow>
          </PortContext.Provider>
          {pending && anchor && end && rect && (
            <svg className="cad-preview" aria-hidden="true">
              <line
                x1={anchor.x - rect.left}
                y1={anchor.y - rect.top}
                x2={end.x - rect.left}
                y2={end.y - rect.top}
                strokeDasharray="6 5"
              />
              <g
                transform={`translate(${end.x - rect.left},${end.y - rect.top})`}
                className={snap ? "snapped" : ""}
              >
                <path d="M-17 0H-4M4 0H17M0 -17V-4M0 4V17" />
                <rect x="-3" y="-3" width="6" height="6" />
              </g>
            </svg>
          )}
          {parameterNode && (
            <section
              className="panel node-parameters-popup"
              aria-label={t("quickParameters")}
            >
              <div className="node-parameters-popup-header">
                <Settings2 size={16} aria-hidden="true" />
                <div>
                  <strong>{t("quickParameters")}</strong>
                  <span className="muted">{parameterNode.id}</span>
                </div>
                <button
                  type="button"
                  className="text"
                  aria-label={t("closeQuickParameters")}
                  onClick={() => setQuickNodeId(null)}
                >
                  <X size={16} aria-hidden="true" />
                </button>
              </div>
              <div
                key={parameterNode.id}
                className="node-parameters-popup-body"
                ref={quickParametersRef}
              />
            </section>
          )}
        </div>
        <div className="canvas-footer">
          <div className="canvas-footer-help editor-hint">
            {pending ? (
              <button
                className="text"
                onClick={() => {
                  setPending(null);
                  setHover(null);
                }}
              >
                {t("wiring")}: {address(pending)}
                <X size={12} />
                {t("cancelWiring")}
              </button>
            ) : (
              <span>{t("clickPorts")}</span>
            )}
            <small>{t("deleteHint")}</small>
          </div>
          {sessionActionsRef && (
            <div className="canvas-session-actions" ref={sessionActionsRef} />
          )}
        </div>
      </section>
      <section className="panel palette" data-ui="module-palette">
        <div className="panel-top">
          <strong>{t("addModules")}</strong>
        </div>
        <div className="palette-body" tabIndex={0} aria-label={t("addModules")}>
          <strong>{t("graphEndpoints")}</strong>
          {endpointOptions.map((endpoint) => (
            <button
              key={endpoint.type}
              className="secondary"
              onClick={() => addEndpoint(endpoint.type)}
            >
              <Plus size={15} />
              <span>{t(endpoint.label)}</span>
            </button>
          ))}
          <strong>{t("addModules")}</strong>
          {modules.map((m) => (
            <button
              key={m.manifest.module_id}
              className="secondary"
              disabled={m.missing_dependencies.length > 0}
              onClick={() => add(m)}
            >
              <Plus size={15} />
              <span>
                {moduleLabel(m, language)}
                <small>v{m.manifest.module_version}</small>
              </span>
            </button>
          ))}
        </div>
      </section>
    </div>
  );
}
