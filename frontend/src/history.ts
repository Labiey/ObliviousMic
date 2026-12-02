import type { Graph } from "./graph";
export class GraphHistory {
  private previous: Graph[] = [];
  private next: Graph[] = [];
  present: Graph;
  constructor(
    graph: Graph,
    public limit = 100,
  ) {
    this.present = structuredClone(graph);
  }
  reset(graph: Graph) {
    this.present = structuredClone(graph);
    this.previous = [];
    this.next = [];
  }
  setLimit(value: number) {
    this.limit = Math.max(1, Math.min(500, value));
    this.previous = this.previous.slice(-this.limit);
    this.next = this.next.slice(-this.limit);
  }
  rebase(update: (graph: Graph) => Graph) {
    this.present = update(this.present);
    this.previous = this.previous.map(update);
    this.next = this.next.map(update);
  }
  update(graph: Graph, record = true) {
    if (JSON.stringify(graph) === JSON.stringify(this.present)) return false;
    if (record) {
      this.previous.push(structuredClone(this.present));
      this.previous = this.previous.slice(-this.limit);
      this.next = [];
    }
    this.present = structuredClone(graph);
    return true;
  }
  commitPreview(before: Graph) {
    if (JSON.stringify(before) === JSON.stringify(this.present)) return;
    this.previous.push(structuredClone(before));
    this.previous = this.previous.slice(-this.limit);
    this.next = [];
  }
  undo() {
    const graph = this.previous.pop();
    if (!graph) return false;
    this.next.push(this.present);
    this.present = graph;
    return true;
  }
  redo() {
    const graph = this.next.pop();
    if (!graph) return false;
    this.previous.push(this.present);
    this.present = graph;
    return true;
  }
  get canUndo() {
    return this.previous.length > 0;
  }
  get canRedo() {
    return this.next.length > 0;
  }
}
