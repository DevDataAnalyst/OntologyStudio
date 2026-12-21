import { useEffect, useState } from "react";
import type { Onto } from "../types";

interface Props {
  onto: Onto;
  selected: { kind: "class" | "edge"; id: string } | null;
  readOnly: boolean;
  edit: (op: string, args: Record<string, unknown>) => Promise<void>;
}

const ROLES = ["fact", "dimension", "entity"];
const FIELD_ROLES = ["key", "dimension", "time", "measure", "attribute", "foreign_key"];

function ClassPanel({ onto, cid, readOnly, edit }: { onto: Onto; cid: string; readOnly: boolean; edit: Props["edit"] }) {
  const c = onto.classes[cid];
  const [desc, setDesc] = useState(c?.description || "");
  const [syn, setSyn] = useState((c?.synonyms || []).join(", "));
  const [rename, setRename] = useState(cid);
  useEffect(() => { setDesc(c?.description || ""); setSyn((c?.synonyms || []).join(", ")); setRename(cid); }, [cid, c]);
  if (!c) return null;
  return (
    <div>
      <h3>{cid}</h3>
      <p className="muted">{c.source_fqn || c.source_table}</p>
      <label>Role
        <select disabled={readOnly} value={String(c.role || "entity")} onChange={(e) => edit("update_class", { cid, role: e.target.value })}>
          {ROLES.map((r) => <option key={r}>{r}</option>)}
        </select>
      </label>
      <label>Description<textarea disabled={readOnly} value={desc} onChange={(e) => setDesc(e.target.value)} /></label>
      <label>Synonyms (comma separated)<input disabled={readOnly} value={syn} onChange={(e) => setSyn(e.target.value)} /></label>
      {!readOnly && <button onClick={() => edit("update_class", { cid, description: desc, synonyms: syn.split(",").map((s) => s.trim()).filter(Boolean) })}>Apply</button>}
      {!readOnly && (
        <div className="row">
          <input value={rename} onChange={(e) => setRename(e.target.value)} />
          <button disabled={!rename || rename === cid} onClick={() => edit("rename_class", { old: cid, new: rename })}>Rename</button>
        </div>
      )}
      <h4>Columns</h4>
      <table className="small">
        <tbody>
          {Object.entries(c.data_properties || {}).map(([pid, p]) => (
            <tr key={pid}>
              <td title={p.sql_type}>{p.source_column || pid}</td>
              <td>
                <select disabled={readOnly} value={p.semantic_role || "attribute"}
                        onChange={(e) => edit("update_property", { cid, pid, semantic_role: e.target.value })}>
                  {[...new Set([...(FIELD_ROLES), p.semantic_role || "attribute"])].map((r) => <option key={r}>{r}</option>)}
                </select>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export default function Inspector({ onto, selected, readOnly, edit }: Props) {
  if (!selected) {
    const sug = (onto.suggested_relationships || []).filter((s) => s.status !== "rejected");
    return (
      <aside className="inspector">
        <h3>{onto.ontology?.name || "Model"}</h3>
        <p className="muted">{Object.keys(onto.classes).length} classes, {Object.keys(onto.object_properties || {}).length / 2 | 0} relationships, {(onto.metrics || []).length} metrics.</p>
        <p className="muted">Click a card or an arrow to edit it.</p>
        {sug.length > 0 && <h4>Suggested joins</h4>}
        {sug.map((s) => (
          <div key={s.id} className="sug">
            {s.domain} → {s.range} <span className="muted">{(s.from_cols || []).join(", ")} = {(s.to_cols || []).join(", ")} · {Math.round((s.confidence || 0) * 100)}%</span>
            {!readOnly && (
              <span className="row">
                <button onClick={() => edit("accept_suggestion", { sid: s.id })}>Accept</button>
                <button onClick={() => edit("reject_suggestion", { sid: s.id })}>Reject</button>
              </span>
            )}
          </div>
        ))}
      </aside>
    );
  }
  if (selected.kind === "class") {
    return <aside className="inspector"><ClassPanel onto={onto} cid={selected.id} readOnly={readOnly} edit={edit} /></aside>;
  }
  const [kind, id] = [selected.id.slice(0, 3), selected.id.slice(4)];
  if (kind === "sug") {
    const s = (onto.suggested_relationships || []).find((x) => x.id === id);
    if (!s) return <aside className="inspector" />;
    return (
      <aside className="inspector">
        <h3>Suggested join</h3>
        <p>{s.domain} → {s.range}</p>
        <p className="muted">{(s.from_cols || []).join(", ")} = {(s.to_cols || []).join(", ")}, confidence {Math.round((s.confidence || 0) * 100)}%</p>
        {s.evidence !== undefined && <pre className="small">{JSON.stringify(s.evidence, null, 1)}</pre>}
        {!readOnly && <div className="row"><button className="primary" onClick={() => edit("accept_suggestion", { sid: id })}>Accept</button>
          <button onClick={() => edit("reject_suggestion", { sid: id })}>Reject</button></div>}
      </aside>
    );
  }
  const p = (onto.object_properties || {})[id];
  if (!p) return <aside className="inspector" />;
  return (
    <aside className="inspector">
      <h3>{p.label || id}</h3>
      <p>{p.domain} → {p.range} <span className="muted">{p.cardinality}</span></p>
      <p className="muted">{(p.join?.from || []).join(", ")} = {(p.join?.to || []).join(", ")}</p>
      {p.confidence !== undefined && <p className="muted">Confidence {Math.round(p.confidence * 100)}% · {p.provenance}</p>}
      {!readOnly && <button className="danger" onClick={() => edit("delete_relationship", { pid: id })}>Delete relationship</button>}
    </aside>
  );
}
