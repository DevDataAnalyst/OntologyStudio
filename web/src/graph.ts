// Model -> graph. Pure functions, so they are unit-tested without a browser (graph.test.ts).
import type { Onto } from "./types";

export interface GNode {
  id: string;
  position: { x: number; y: number };
  data: { label: string; role: string; columns: number; rows?: number; source?: string };
  type: "cls";
}

export interface GEdge {
  id: string;
  source: string;
  target: string;
  label: string;
  data: { kind: "relationship" | "suggestion"; pid?: string; sid?: string; confidence?: number; cardinality?: string };
  animated?: boolean;
  style?: Record<string, string | number>;
}

/** The join-owning side of each relationship pair: the one drawn as an edge. */
export function forwardRelationships(onto: Onto): [string, NonNullable<Onto["object_properties"]>[string]][] {
  const props = onto.object_properties || {};
  return Object.entries(props).filter(([, p]) => {
    if (p.join && (p.join.from?.length || p.join.to?.length)) return true;
    return p.cardinality !== "one-to-many" && !(p.inverse && props[p.inverse]?.join);
  });
}

/** Saved layout first; classes without one go on a grid, facts in the middle row. */
export function layout(onto: Onto): Record<string, { x: number; y: number }> {
  const saved = onto.layout || {};
  const ids = Object.keys(onto.classes);
  const missing = ids.filter((id) => !saved[id]);
  const out: Record<string, { x: number; y: number }> = { ...saved };
  const facts = missing.filter((id) => onto.classes[id].role === "fact");
  const others = missing.filter((id) => onto.classes[id].role !== "fact");
  const perRow = Math.max(3, Math.ceil(Math.sqrt(others.length + 1)) + 1);
  others.forEach((id, i) => {
    const row = Math.floor(i / perRow);
    out[id] = { x: (i % perRow) * 260, y: (row >= 1 ? row + 1 : row) * 200 };
  });
  facts.forEach((id, i) => (out[id] = { x: 130 + i * 260, y: 200 }));
  return out;
}

export function toGraph(onto: Onto, showSuggestions = true): { nodes: GNode[]; edges: GEdge[] } {
  const pos = layout(onto);
  const nodes: GNode[] = Object.entries(onto.classes).map(([id, c]) => ({
    id,
    type: "cls",
    position: pos[id],
    data: {
      label: id,
      role: String(c.role || "entity"),
      columns: Object.keys(c.data_properties || {}).length,
      rows: typeof c.instance_count === "number" ? c.instance_count : undefined,
      source: c.source_fqn || c.source_table,
    },
  }));
  const edges: GEdge[] = forwardRelationships(onto)
    .filter(([, p]) => onto.classes[p.domain] && onto.classes[p.range])
    .map(([pid, p]) => ({
      id: `rel:${pid}`,
      source: p.domain,
      target: p.range,
      label: p.label || pid,
      data: { kind: "relationship", pid, confidence: p.confidence, cardinality: p.cardinality },
    }));
  if (showSuggestions) {
    for (const s of onto.suggested_relationships || []) {
      if (s.status === "rejected" || !onto.classes[s.domain] || !onto.classes[s.range]) continue;
      edges.push({
        id: `sug:${s.id}`,
        source: s.domain,
        target: s.range,
        label: `suggested ${Math.round((s.confidence || 0) * 100)}%`,
        data: { kind: "suggestion", sid: s.id, confidence: s.confidence },
        animated: true,
        style: { strokeDasharray: "6 4", opacity: 0.8 },
      });
    }
  }
  return { nodes, edges };
}

export function positionsOf(nodes: { id: string; position: { x: number; y: number } }[]) {
  const out: Record<string, { x: number; y: number }> = {};
  for (const n of nodes) out[n.id] = { x: Math.round(n.position.x), y: Math.round(n.position.y) };
  return out;
}
