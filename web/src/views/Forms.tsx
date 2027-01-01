import { useState } from "react";
import type { Metric, Onto } from "../types";

interface Props { onto: Onto; readOnly: boolean; edit: (op: string, args: Record<string, unknown>) => Promise<void> }

const EMPTY: Metric = { name: "", base_class: "", sql: "", description: "" };

export default function Forms({ onto, readOnly, edit }: Props) {
  const [m, setM] = useState<Metric>(EMPTY);
  const classes = Object.keys(onto.classes);
  return (
    <div className="forms">
      <div className="card">
        <h3>Classes</h3>
        <table>
          <thead><tr><th>Class</th><th>Role</th><th>Source</th><th>Description</th></tr></thead>
          <tbody>
            {Object.entries(onto.classes).map(([cid, c]) => (
              <tr key={cid}>
                <td>{cid}</td>
                <td>
                  <select disabled={readOnly} value={String(c.role || "entity")} onChange={(e) => edit("update_class", { cid, role: e.target.value })}>
                    {["fact", "dimension", "entity"].map((r) => <option key={r}>{r}</option>)}
                  </select>
                </td>
                <td className="muted">{c.source_fqn || c.source_table}</td>
                <td>{c.description}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="card">
        <h3>Metrics</h3>
        <table>
          <thead><tr><th>Name</th><th>Base class</th><th>SQL</th><th>Description</th><th /></tr></thead>
          <tbody>
            {(onto.metrics || []).map((x) => (
              <tr key={x.name}>
                <td>{x.name}</td><td>{x.base_class}</td><td><code>{x.sql}</code></td><td>{x.description}</td>
                <td>{!readOnly && <span className="row">
                  <button onClick={() => setM({ ...EMPTY, ...x })}>Edit</button>
                  <button className="danger" onClick={() => edit("delete_metric", { name: x.name })}>Delete</button>
                </span>}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {!readOnly && (
          <div className="grid2">
            <label>Name<input value={m.name} onChange={(e) => setM({ ...m, name: e.target.value })} /></label>
            <label>Base class
              <select value={m.base_class} onChange={(e) => setM({ ...m, base_class: e.target.value })}>
                <option value="" />{classes.map((c) => <option key={c}>{c}</option>)}
              </select>
            </label>
            <label className="span2">SQL (an aggregate, e.g. SUM(net_amount))<input value={m.sql} onChange={(e) => setM({ ...m, sql: e.target.value })} /></label>
            <label className="span2">Description<input value={m.description} onChange={(e) => setM({ ...m, description: e.target.value })} /></label>
            <button className="primary" disabled={!m.name || !m.base_class || !m.sql}
                    onClick={async () => { await edit("upsert_metric", { ...m }); setM(EMPTY); }}>Add or update metric</button>
          </div>
        )}
      </div>
    </div>
  );
}
