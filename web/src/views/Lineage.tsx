import { Background, Controls, MarkerType, ReactFlow, type Edge, type Node } from "@xyflow/react";
import { useEffect, useMemo, useState } from "react";
import { api, enc } from "../api";
import type { OpenModel } from "./Editor";

interface LineageResp {
  classes: { class: string; source?: string; provenance?: string; fields: { field: string; column?: string; provenance?: string }[] }[];
  metrics: { name: string; base_class?: string; sql?: string; provenance?: string }[];
  platform: { tables: { source: string; target: string; events: number; source_external?: boolean; target_external?: boolean }[] };
}

export default function Lineage({ model }: { model: OpenModel }) {
  const [d, setD] = useState<LineageResp | null>(null);
  const [err, setErr] = useState("");
  useEffect(() => {
    api<LineageResp>(`/api/models/${enc(model.name)}/lineage?version=${enc(model.version)}&branch=${enc(model.branch)}`)
      .then(setD).catch((e) => setErr(e.message));
  }, [model.name, model.version, model.branch]);

  const flow = useMemo(() => {
    if (!d) return { nodes: [] as Node[], edges: [] as Edge[] };
    const ids = new Set<string>();
    d.platform.tables.forEach((e) => { ids.add(e.source); ids.add(e.target); });
    d.classes.forEach((c) => ids.add(c.class));
    const inModel = new Set(d.classes.map((c) => c.class));
    // upstream tables to the left, model classes in the middle, downstream to the right
    const col = (id: string) => inModel.has(id) ? 1 : d.platform.tables.some((e) => e.source === id && inModel.has(e.target)) ? 0 : 2;
    const perCol = [0, 0, 0];
    const nodes: Node[] = [...ids].map((id) => {
      const c = col(id);
      return { id, position: { x: c * 320, y: perCol[c]++ * 70 }, data: { label: id },
               className: inModel.has(id) ? "lin-model" : "lin-ext" };
    });
    const edges: Edge[] = d.platform.tables.map((e, i) => ({
      id: `l${i}`, source: e.source, target: e.target, label: `${e.events}`, markerEnd: { type: MarkerType.ArrowClosed },
    }));
    return { nodes, edges };
  }, [d]);

  if (err) return <p className="bad">{err}</p>;
  if (!d) return <p className="muted">Loading lineage…</p>;
  return (
    <div className="forms">
      <div className="card">
        <h3>Platform lineage</h3>
        {d.platform.tables.length === 0
          ? <p className="muted">No recorded lineage for these tables (the scan reads Unity Catalog system tables when it can).</p>
          : <div className="graph small-graph"><ReactFlow nodes={flow.nodes} edges={flow.edges} fitView><Background /><Controls /></ReactFlow></div>}
      </div>
      <div className="card">
        <h3>Model lineage</h3>
        <table className="small">
          <thead><tr><th>Class</th><th>Source</th><th>Columns</th></tr></thead>
          <tbody>
            {d.classes.map((c) => (
              <tr key={c.class}><td>{c.class}</td><td>{c.source}</td>
                <td>{c.fields.map((f) => f.column || f.field).join(", ")}</td></tr>
            ))}
          </tbody>
        </table>
        <h4>Metrics</h4>
        <table className="small">
          <tbody>{d.metrics.map((m) => <tr key={m.name}><td>{m.name}</td><td>{m.base_class}</td><td><code>{m.sql}</code></td><td className="muted">{m.provenance}</td></tr>)}</tbody>
        </table>
      </div>
    </div>
  );
}
