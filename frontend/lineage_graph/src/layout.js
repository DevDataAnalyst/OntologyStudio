// Left-to-right layout (upstream on the left, downstream on the right) with dagre.
import dagre from "@dagrejs/dagre";

export const CARD_W = 300;
export const PAGE = 8;

// Card height as drawn by LineageNode (keep in step with lineage.css)
export function cardHeight(n, visibleCols) {
  const rows = Math.max(1, visibleCols);
  const pager = (n.columns || []).length > PAGE ? 30 : 0;
  const tags = (n.tags || []).length ? 26 : 0;
  const owner = n.owner ? 22 : 0;
  return 18 + 50 + owner + tags + 34 + 22 + rows * 26 + pager + 10;
}

export function layout(nodes, edges, heights) {
  const g = new dagre.graphlib.Graph();
  g.setGraph({ rankdir: "LR", nodesep: 26, ranksep: 140, marginx: 20, marginy: 20 });
  g.setDefaultEdgeLabel(() => ({}));
  nodes.forEach((n) => g.setNode(n.id, { width: CARD_W, height: heights[n.id] || 300 }));
  edges.forEach((e) => { if (g.hasNode(e.source) && g.hasNode(e.target)) g.setEdge(e.source, e.target); });
  dagre.layout(g);
  const pos = {};
  nodes.forEach((n) => {
    const p = g.node(n.id);
    pos[n.id] = { x: p.x - CARD_W / 2, y: p.y - (heights[n.id] || 300) / 2 };
  });
  return pos;
}

// Column-level lineage closure: every column upstream and downstream of (table, col)
export function columnClosure(colEdges, table, col) {
  const key = (t, c) => t + "\u0000" + String(c).toLowerCase();
  const fwd = new Map(), back = new Map();
  colEdges.forEach((e) => {
    const s = key(e.source, e.scol), t = key(e.target, e.tcol);
    if (!fwd.has(s)) fwd.set(s, []);
    if (!back.has(t)) back.set(t, []);
    fwd.get(s).push({ k: t, e });
    back.get(t).push({ k: s, e });
  });
  const start = key(table, col);
  const cols = new Set([start]);
  const used = new Set();
  [fwd, back].forEach((m) => {
    const stack = [start];
    const seen = new Set([start]);
    while (stack.length) {
      const k = stack.pop();
      (m.get(k) || []).forEach(({ k: nk, e }) => {
        used.add(e);
        cols.add(nk);
        if (!seen.has(nk)) { seen.add(nk); stack.push(nk); }
      });
    }
  });
  return { cols, edges: [...used], key };
}

// The columns a card shows for a search text and page (cards and edges both use this)
export function visibleColumns(n, q, page) {
  const all = n.columns || [];
  const qq = String(q || "").trim().toLowerCase();
  const cols = qq ? all.filter((c) => c.name.toLowerCase().includes(qq)) : all;
  const pages = Math.max(1, Math.ceil(cols.length / PAGE));
  const p = Math.max(0, Math.min(page || 0, pages - 1));
  return { cols, shown: cols.slice(p * PAGE, p * PAGE + PAGE), page: p, pages };
}
