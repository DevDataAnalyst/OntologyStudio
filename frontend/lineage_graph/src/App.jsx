// Lineage diagram for the 🧬 Lineage tab (React Flow + dagre).
// args   : graph {nodes, edges, col_edges}, height, message
// events : expand {table, dir: up|down}, root {table}
import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  ReactFlow, ReactFlowProvider, Background, Controls, MiniMap, MarkerType,
  useNodesState, useReactFlow
} from "@xyflow/react";
import LineageNode from "./LineageNode.jsx";
import { layout, cardHeight, columnClosure, visibleColumns, PAGE } from "./layout.js";
import { send, setFrameHeight, onRender } from "./streamlit.js";
import { themedPalette, cssVars } from "./theme.js";

const nodeTypes = { lineage: LineageNode };
const lc = (s) => String(s || "").toLowerCase();

function Flow() {
  const [args, setArgs] = useState(null);
  const [theme, setTheme] = useState(null);
  useEffect(() => onRender((a, t) => { setArgs(a); setTheme(t); }), []);

  const height = (args && args.height) || 720;
  useEffect(() => { setFrameHeight(height + 2); }, [height]);
  const dark = theme && (theme.base === "dark" || theme.base === "light") ? theme.base === "dark" : !!(args && args.dark);
  const pal = useMemo(() => themedPalette(theme, dark), [JSON.stringify(theme), dark]); // eslint-disable-line

  const graph = (args && args.graph) || { nodes: [], edges: [], col_edges: [] };
  const sig = JSON.stringify([graph.nodes.map((n) => [n.id, n.columns.length, n.expanded]), graph.edges.map((e) => e.id)]);
  const byId = useMemo(() => new Map(graph.nodes.map((n) => [n.id, n])), [sig]); // eslint-disable-line

  const [selTable, setSelTable] = useState(null);
  const [selCol, setSelCol] = useState(null);
  const [pages, setPages] = useState({});
  const [queries, setQueries] = useState({});
  const [find, setFind] = useState("");
  const [allCols, setAllCols] = useState(false);
  const [busy, setBusy] = useState("");
  const [info, setInfo] = useState(null);       // {table, col, rect}: the open ⓘ explanation
  const [nodes, setNodes, onNodesChange] = useNodesState([]);
  const rf = useReactFlow();
  const lastSig = useRef("");
  const stageRef = useRef(null);
  // Streamlit tabs mount hidden iframes at zero width: fit again once the stage really gets its size
  useEffect(() => {
    if (!stageRef.current || !window.ResizeObserver) return undefined;
    let t = null, last = "";
    const ro = new ResizeObserver(([e]) => {
      const { width, height: h } = e.contentRect;
      const k = Math.round(width / 40) + "x" + Math.round(h / 40);
      if (width < 50 || h < 50 || k === last) return;
      last = k;
      clearTimeout(t);
      t = setTimeout(() => rf.fitView({ padding: 0.12, maxZoom: 1 }), 120);
    });
    ro.observe(stageRef.current);
    return () => { ro.disconnect(); clearTimeout(t); };
  }, [rf]);

  const colKey = (t, c) => t + "\u0000" + lc(c);
  const closure = useMemo(() => (selCol ? columnClosure(graph.col_edges || [], selCol.table, selCol.col) : null),
    [selCol, sig]); // eslint-disable-line
  const hlCols = closure ? closure.cols : new Set();
  const linkedCols = useMemo(() => {
    const s = new Set();
    (graph.col_edges || []).forEach((e) => { s.add(colKey(e.source, e.scol)); s.add(colKey(e.target, e.tcol)); });
    return s;
  }, [sig]); // eslint-disable-line
  const hlTables = useMemo(() => new Set([...hlCols].map((k) => k.split("\u0000")[0])), [closure]); // eslint-disable-line
  const hits = useMemo(() => {
    const q = find.trim().toLowerCase();
    return new Set(q ? graph.nodes.filter((n) => n.id.includes(q)).map((n) => n.id) : []);
  }, [find, sig]); // eslint-disable-line

  // pick a column: trace it, and flip every card to the page that shows its traced columns
  const selectCol = useCallback((table, col) => {
    if (selCol && selCol.table === table && lc(selCol.col) === lc(col)) { setSelCol(null); return; }
    const c = columnClosure(graph.col_edges || [], table, col);
    setSelCol({ table, col });
    setSelTable(null);
    setPages((old) => {
      const next = { ...old };
      graph.nodes.forEach((n) => {
        const { cols } = visibleColumns(n, queries[n.id], 0);
        const i = cols.findIndex((x) => c.cols.has(colKey(n.id, x.name)));
        if (i >= 0) next[n.id] = Math.floor(i / PAGE);
      });
      return next;
    });
  }, [selCol, sig, queries]); // eslint-disable-line

  const ui = {
    selTable, selCol, hlCols, linkedCols, hits, colKey,
    infoKey: info ? colKey(info.table, info.col.name) : null,
    explain: (table, col, rect) => setInfo((o) => (o && o.table === table && o.col.name === col.name ? null
      : { table, col, rect: { left: rect.left, right: rect.right, top: rect.top, bottom: rect.bottom } })),
    dimTable: (id) => (closure ? !hlTables.has(id) : false),
    page: (id) => pages[id] || 0,
    setPage: (id, p) => setPages((o) => ({ ...o, [id]: p })),
    query: (id) => queries[id] || "",
    setQuery: (id, q) => { setQueries((o) => ({ ...o, [id]: q })); setPages((o) => ({ ...o, [id]: 0 })); },
    selectTable: (id) => { setSelTable(id); setSelCol(null); },
    selectCol,
    expand: (table, dir) => { setBusy(`Loading ${dir === "up" ? "upstream" : "downstream"} of ${table} …`); send({ type: "expand", table, dir }); },
    makeRoot: (table) => { setBusy(`Starting the lineage at ${table} …`); send({ type: "root", table }); }
  };

  // new graph from Python: lay it out; otherwise only refresh the cards' data
  useEffect(() => {
    const fresh = sig !== lastSig.current;
    if (fresh) {
      lastSig.current = sig;
      setBusy("");
      setSelCol((s) => (s && byId.has(s.table) ? s : null));
      setSelTable((s) => (s && byId.has(s) ? s : null));
      const heights = {};
      graph.nodes.forEach((n) => { heights[n.id] = cardHeight(n, Math.min(PAGE, (n.columns || []).length)); });
      const pos = layout(graph.nodes, graph.edges, heights);
      // a fresh layout every time the set of tables changes keeps upstream left and downstream right
      setNodes(graph.nodes.map((n) => ({ id: n.id, type: "lineage", position: pos[n.id],
                                         data: { node: n, ui }, dragHandle: ".hd" })));
      setTimeout(() => rf.fitView({ padding: 0.12, maxZoom: 1, duration: 200 }), 150);
    } else {
      setNodes((old) => old.map((o) => ({ ...o, data: { node: byId.get(o.id) || o.data.node, ui } })));
    }
  }, [sig, selTable, selCol, pages, queries, find, closure, info]); // eslint-disable-line

  useEffect(() => {
    const k = (e) => { if (e.key === "Escape") setInfo(null); };
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, []);
  useEffect(() => { setInfo(null); }, [sig]);

  // edges: table lineage always; column lineage for the traced column (or all, when asked)
  const edges = useMemo(() => {
    const vis = new Map(graph.nodes.map((n) => [n.id, new Set(visibleColumns(n, queries[n.id], pages[n.id] || 0).shown.map((c) => lc(c.name)))]));
    const showCols = closure ? closure.edges : allCols ? graph.col_edges || [] : [];
    const colActive = showCols.length > 0;
    const tableEdges = graph.edges.map((e) => {
      const on = selTable && (e.source === selTable || e.target === selTable);
      const color = on ? pal.accent : pal.edge;
      return {
        id: "t:" + e.id, source: e.source, target: e.target, sourceHandle: "out", targetHandle: "in",
        style: { stroke: color, strokeWidth: on ? 2.2 : 1.4, opacity: colActive ? 0.25 : 1 },
        markerEnd: { type: MarkerType.ArrowClosed, color, width: 16, height: 16 },
        zIndex: 0
      };
    });
    const colEdges = showCols.filter((c) => byId.has(c.source) && byId.has(c.target)).map((c, i) => {
      const sv = vis.get(c.source).has(lc(c.scol)), tv = vis.get(c.target).has(lc(c.tcol));
      const color = closure ? pal.accent : pal.lin;
      return {
        id: `c:${i}:${c.source}.${c.scol}->${c.target}.${c.tcol}`, source: c.source, target: c.target,
        sourceHandle: sv ? "out:" + lc(c.scol) : "out", targetHandle: tv ? "in:" + lc(c.tcol) : "in",
        style: { stroke: color, strokeWidth: 1.8, strokeDasharray: sv && tv ? undefined : "4 4" },
        markerEnd: { type: MarkerType.ArrowClosed, color, width: 14, height: 14 },
        zIndex: 5
      };
    });
    return [...tableEdges, ...colEdges];
  }, [sig, selTable, closure, allCols, pages, queries, pal]); // eslint-disable-line

  const wrapStyle = useMemo(() => {
    const o = { height };
    cssVars(pal).split(";").forEach((kv) => { const i = kv.indexOf(":"); if (i > 0) o[kv.slice(0, i)] = kv.slice(i + 1); });
    return o;
  }, [pal, height]);
  const sel = selTable ? byId.get(selTable) : null;
  const ups = sel ? graph.edges.filter((e) => e.target === sel.id) : [];
  const downs = sel ? graph.edges.filter((e) => e.source === sel.id) : [];
  const message = busy || (args && args.message) || "";

  return (
    <div id="wrap" className={dark ? "dark" : ""} style={wrapStyle}>
      <div id="bar">
        <input type="search" placeholder="Find table…" value={find} onChange={(e) => setFind(e.target.value)} />
        {find.trim() ? <span className="muted">{hits.size} found</span> : null}
        <label className="tg"><input type="checkbox" checked={allCols} onChange={(e) => setAllCols(e.target.checked)} />
          Show all column lineage</label>
        <button onClick={() => rf.fitView({ padding: 0.12, maxZoom: 1, duration: 200 })}>Fit</button>
        {selCol ? <button onClick={() => setSelCol(null)}>Clear column trace</button> : null}
        <span className="muted hint">Click a column to trace it · ⊕ on a card loads one more hop · double-click a card to start there</span>
      </div>
      <div id="stage" ref={stageRef}>
        {graph.nodes.length ? (
          <ReactFlow nodes={nodes} edges={edges} nodeTypes={nodeTypes} onNodesChange={onNodesChange}
                     colorMode={dark ? "dark" : "light"} minZoom={0.1} maxZoom={2} fitView
                     nodesConnectable={false} edgesFocusable={false} proOptions={{ hideAttribution: true }}
                     onMoveStart={() => setInfo(null)}
                     onPaneClick={() => { setSelTable(null); setSelCol(null); setInfo(null); }}>
            <Background variant="dots" gap={18} size={1.2} color={pal.grid} />
            <Controls showInteractive={false} position="bottom-left" />
            <MiniMap pannable zoomable position="bottom-right" nodeColor={(n) => (n.data.node.root ? pal.accent : pal.cardLine)}
                     maskColor={dark ? "rgba(0,0,0,.55)" : "rgba(240,240,240,.6)"} style={{ background: pal.panel, width: 170, height: 110 }} />
          </ReactFlow>
        ) : <div className="empty">No lineage to show yet.</div>}
        {message ? <div id="status">{message}</div> : null}
        {info ? <Explain info={info} onClose={() => setInfo(null)} /> : null}
        {sel ? (
          <div id="panel">
            <button className="x" onClick={() => setSelTable(null)} title="Close">×</button>
            <div className="pk">{sel.kind}</div>
            <div className="pt">{sel.name}</div>
            <div className="muted mono">{sel.id}</div>
            {sel.owner ? <div className="row"><span className="muted">Owner</span> {sel.owner}</div> : null}
            {sel.cls ? <div className="row"><span className="muted">Model class</span> {sel.cls}</div> : null}
            {sel.comment ? <div className="desc">{sel.comment}</div> : null}
            {sel.tags.length ? <div className="chips">{sel.tags.map((t, i) => <span key={i} className="tag"><b>{t.k}</b>{t.v ? ": " + t.v : ""}</span>)}</div> : null}
            <div className="sec">Upstream ({ups.length})</div>
            {ups.map((e) => <div key={e.id} className="lk" onClick={() => setSelTable(e.source)}>{e.source}<small>{e.events} events · {e.last}</small></div>)}
            <div className="sec">Downstream ({downs.length})</div>
            {downs.map((e) => <div key={e.id} className="lk" onClick={() => setSelTable(e.target)}>{e.target}<small>{e.events} events · {e.last}</small></div>)}
            {!sel.root ? <button className="primary" onClick={() => ui.makeRoot(sel.id)}>Start lineage here</button> : null}
          </div>
        ) : null}
      </div>
    </div>
  );
}

// The ⓘ explanation: how a derived field is calculated, in plain words, next to the button
function Explain({ info, onClose }) {
  const { col, table, rect } = info;
  const x = col.logic || {};
  const W = 340;
  const ref = useRef(null);
  const [pos, setPos] = useState({ left: rect.right + 8, top: rect.top - 8 });
  useEffect(() => {
    const h = ref.current ? ref.current.offsetHeight : 200;
    let left = rect.right + 8;
    if (left + W > window.innerWidth - 8) left = Math.max(8, rect.left - W - 8);
    const top = Math.max(8, Math.min(rect.top - 8, window.innerHeight - h - 8));
    setPos({ left, top });
  }, [rect.left, rect.top]); // eslint-disable-line
  const [showSql, setShowSql] = useState(false);
  const short = (s) => { const p = s.split("."); return { col: p[p.length - 1], tbl: p.slice(0, -1).join(".") }; };
  return (
    <div id="explain" ref={ref} style={{ left: pos.left, top: pos.top, width: W }} role="dialog"
         onMouseDown={(e) => e.stopPropagation()}>
      <button className="x" onClick={onClose} title="Close (Esc)">×</button>
      <div className="et">{col.name}</div>
      <div className="muted es">{table.split(".").slice(-1)[0]} · {col.type || "?"}</div>
      {x.summary ? <p className="sum">{x.summary}</p> : null}
      {x.comment ? <p className="cmt"><span className="muted">Description: </span>{x.comment}</p> : null}
      {x.steps && x.steps.length ? (
        <>
          <div className="eh">How the rows are formed</div>
          <ul>{x.steps.map((s, i) => <li key={i}>{s}</li>)}</ul>
        </>
      ) : null}
      {x.sources && x.sources.length ? (
        <>
          <div className="eh">Built from</div>
          <ul className="src">{x.sources.map((s) => { const p = short(s); return <li key={s}><b>{p.col}</b> <span className="muted">{p.tbl}</span></li>; })}</ul>
        </>
      ) : null}
      {x.note ? <p className="muted">{x.note}</p> : null}
      {x.formula ? (
        <div className="sql">
          <button className="link" onClick={() => setShowSql(!showSql)}>{showSql ? "Hide SQL" : "Show SQL"}</button>
          {showSql ? <pre>{x.formula}</pre> : null}
        </div>
      ) : null}
      {x.origin ? <div className="muted orig">Source: {x.origin}</div> : null}
    </div>
  );
}

export default function App() {
  return <ReactFlowProvider><Flow /></ReactFlowProvider>;
}
