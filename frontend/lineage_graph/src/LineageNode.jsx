// One table / view card: kind, name, owner, tags, column search and a paged column list.
// Every visible column has its own handles, so column lineage edges start and end on the row.
import React, { memo, useEffect } from "react";
import { Handle, Position, useUpdateNodeInternals } from "@xyflow/react";
import { PAGE, visibleColumns } from "./layout.js";
import { typeGlyph } from "./types.js";

const Calendar = () => (
  <svg width="13" height="13" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.4">
    <rect x="2" y="3" width="12" height="11" rx="1.5" /><path d="M2 6.5h12M5 1.5v3M11 1.5v3" />
  </svg>
);
const TableIcon = ({ kind }) => (
  <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.3">
    {/view/i.test(kind)
      ? <><rect x="1.5" y="2.5" width="13" height="11" rx="1.5" /><path d="M1.5 6h13" /><circle cx="6" cy="10" r="1.6" /><circle cx="10.5" cy="10" r="1.6" /></>
      : <><rect x="1.5" y="2.5" width="13" height="11" rx="1.5" /><path d="M1.5 6h13M1.5 9.5h13M6 6v7.5" /></>}
  </svg>
);
const Person = () => (
  <svg width="13" height="13" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.4">
    <circle cx="8" cy="5" r="3" /><path d="M2.5 14.5c.8-3 3-4.5 5.5-4.5s4.7 1.5 5.5 4.5" />
  </svg>
);

function LineageNode({ id, data }) {
  const { node: n, ui } = data;
  const update = useUpdateNodeInternals();
  const q = ui.query(id);
  const { cols, shown, page: p, pages } = visibleColumns(n, q, ui.page(id));
  useEffect(() => { update(id); }, [p, q, cols.length, id, update]);

  const tags = n.tags || [];
  const sel = ui.selTable === id;
  const dim = ui.dimTable(id);
  return (
    <div className={"ln" + (n.root ? " root" : "") + (sel ? " sel" : "") + (dim ? " dim" : "") + (ui.hits.has(id) ? " hit" : "")}>
      <div className="kind">{n.kind}{n.root ? " · start" : ""}{n.in_model ? " · in model" : ""}</div>
      <div className="card">
        <Handle type="target" position={Position.Left} id="in" className="h hdr" />
        <Handle type="source" position={Position.Right} id="out" className="h hdr" />
        {!n.root && !n.expanded.up && (
          <button className="exp left nodrag" title="Show what feeds this table"
                  onClick={(e) => { e.stopPropagation(); ui.expand(id, "up"); }}>+</button>
        )}
        {!n.expanded.down && (
          <button className="exp right nodrag" title="Show what this table feeds"
                  onClick={(e) => { e.stopPropagation(); ui.expand(id, "down"); }}>+</button>
        )}
        <div className="hd" onClick={() => ui.selectTable(id)} onDoubleClick={() => ui.makeRoot(id)}
             title={`${id}\nClick for details · double-click to start the lineage here`}>
          <span className="ico"><TableIcon kind={n.kind} /></span>
          <span className="nm">
            <b>{n.name}</b>
            <small>{n.schema}</small>
          </span>
        </div>
        {n.owner ? <div className="owner"><Person /> {n.owner}</div> : null}
        {tags.length ? (
          <div className="tags">
            <span className="tag" title={tags.map((t) => t.k + (t.v ? ": " + t.v : "")).join("\n")}>
              <b>{tags[0].k}</b>{tags[0].v ? ": " + tags[0].v : ""}
            </span>
            {tags.length > 1 ? <span className="tag more">+{tags.length - 1}</span> : null}
          </div>
        ) : null}
        <input className="search nodrag" placeholder="Search columns..." value={q}
               onChange={(e) => ui.setQuery(id, e.target.value)} />
        <div className="count">{cols.length} column{cols.length === 1 ? "" : "s"}</div>
        <div className="cols">
          {shown.map((c) => {
            const k = ui.colKey(id, c.name);
            const on = ui.hlCols.has(k);
            const isSel = ui.selCol && ui.selCol.table === id && ui.selCol.col.toLowerCase() === c.name.toLowerCase();
            const tg = typeGlyph(c.type);
            const linked = ui.linkedCols.has(k);
            return (
              <div key={c.name} className={"col nodrag" + (on ? " on" : "") + (isSel ? " sel" : "") + (linked ? " linked" : "")}
                   onClick={(e) => { e.stopPropagation(); ui.selectCol(id, c.name); }}
                   title={`${c.name} · ${c.type || "?"}${linked ? "\nClick to trace its column lineage" : ""}`}>
                <Handle type="target" position={Position.Left} id={"in:" + c.name.toLowerCase()} className="h" />
                <span className={"tg " + tg.c}>{tg.c === "date" ? <Calendar /> : tg.g}</span>
                <span className="cn">{c.name}</span>
                {c.logic ? (
                  <button className={"info nodrag" + (ui.infoKey === k ? " open" : "")} aria-label={`How ${c.name} is calculated`}
                          title="How is this field calculated?"
                          onMouseDown={(e) => e.stopPropagation()}
                          onClick={(e) => { e.stopPropagation(); ui.explain(id, c, e.currentTarget.getBoundingClientRect()); }}>i</button>
                ) : null}
                {linked ? <span className="dot" /> : null}
                <Handle type="source" position={Position.Right} id={"out:" + c.name.toLowerCase()} className="h" />
              </div>
            );
          })}
          {!shown.length ? <div className="col empty">No columns{q ? " match" : " listed"}</div> : null}
        </div>
        {cols.length > PAGE ? (
          <div className="pager nodrag">
            <button disabled={p === 0} onClick={() => ui.setPage(id, p - 1)}>‹ Previous</button>
            <span>{p + 1} / {pages}</span>
            <button disabled={p >= pages - 1} onClick={() => ui.setPage(id, p + 1)}>Next ›</button>
          </div>
        ) : null}
      </div>
    </div>
  );
}

export default memo(LineageNode);
