import { connectionError, type Graph, type Module } from "./graph";
export type Endpoint = {
  node: string;
  port: string;
  direction: "input" | "output";
};
export type LocatedPort = { endpoint: Endpoint; x: number; y: number };
export const address = (e: Endpoint) => `${e.node}.${e.port}`;
export const samePort = (a: Endpoint, b: Endpoint) =>
  address(a) === address(b) && a.direction === b.direction;
export function connectionPair(a: Endpoint, b: Endpoint) {
  if (a.direction === b.direction) return null;
  return {
    from: address(a.direction === "output" ? a : b),
    to: address(a.direction === "input" ? a : b),
  };
}
export function compatible(
  a: Endpoint,
  b: Endpoint,
  graph: Graph,
  modules: Module[],
) {
  const pair = connectionPair(a, b);
  return Boolean(pair && !connectionError(graph, modules, pair.from, pair.to));
}
export function nearestPort(
  x: number,
  y: number,
  locations: LocatedPort[],
  start: Endpoint | null,
  graph: Graph,
  modules: Module[],
  radius = 24,
) {
  return (
    locations
      .filter(
        (p) =>
          Math.hypot(p.x - x, p.y - y) <= radius &&
          (!start ||
            (!samePort(start, p.endpoint) &&
              compatible(start, p.endpoint, graph, modules))),
      )
      .sort(
        (a, b) => Math.hypot(a.x - x, a.y - y) - Math.hypot(b.x - x, b.y - y),
      )[0] || null
  );
}
export function freshNodeId(moduleId: string, graph: Graph) {
  const base = moduleId.split(".").at(-1)!.replace(/[^\w]/g, "_");
  let index = 1;
  while (graph.nodes.some((n) => n.id === `${base}_${index}`)) index++;
  return `${base}_${index}`;
}
