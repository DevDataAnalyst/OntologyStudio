// Auto-layout for the Svelvet diagram: dagre (layered) for connected classes, a grid for loose ones.
// Positions are card CENTRES, the same convention the D3 diagram saves in onto["layout"],
// so a layout made in one diagram opens in the other.
import dagre from "@dagrejs/dagre";

export function cardSize(n) {
  if (n.role === "external") return { w: Math.min(220, Math.max(110, String(n.label || n.id).length * 7.2 + 34)), h: 32 };
  return { w: Math.min(260, Math.max(176, String(n.label || n.id).length * 8 + 70)), h: 60 };
}

export function autoLayout(nodes, links, direction = "LR") {
  const g = new dagre.graphlib.Graph({ multigraph: true });
  g.setGraph({ rankdir: direction, nodesep: 34, ranksep: direction === "LR" ? 160 : 100, edgesep: 18,
               marginx: 20, marginy: 20 });
  g.setDefaultEdgeLabel(() => ({}));
  const degree = new Map(nodes.map((n) => [n.id, 0]));
  links.forEach((l) => {
    if (l.source === l.target) return;
    degree.set(l.source, (degree.get(l.source) || 0) + 1);
    degree.set(l.target, (degree.get(l.target) || 0) + 1);
  });
  const connected = nodes.filter((n) => degree.get(n.id) > 0);
  const loose = nodes.filter((n) => !degree.get(n.id));
  connected.forEach((n) => { const s = cardSize(n); g.setNode(n.id, { width: s.w, height: s.h }); });
  links.forEach((l, i) => {
    if (l.source === l.target || !g.hasNode(l.source) || !g.hasNode(l.target)) return;
    // lineage and relationships both read left to right: source feeds / points to target
    g.setEdge(l.source, l.target, { weight: l.kind === "rel" ? 2 : 1, minlen: 1 }, "e" + i);
  });
  const out = {};
  let maxY = 0, minX = 0;
  if (connected.length) {
    dagre.layout(g);
    connected.forEach((n) => {
      const p = g.node(n.id);
      out[n.id] = { x: p.x, y: p.y };
      maxY = Math.max(maxY, p.y + p.height / 2);
    });
    minX = Math.min(...connected.map((n) => out[n.id].x - g.node(n.id).width / 2));
  }
  // classes with no relationships: a tidy grid under the layered part
  const cols = Math.max(1, Math.ceil(Math.sqrt(loose.length * 2)));
  loose.forEach((n, i) => {
    const s = cardSize(n);
    out[n.id] = { x: minX + 20 + (i % cols) * 280 + s.w / 2, y: maxY + 80 + Math.floor(i / cols) * 90 };
  });
  return out;
}

// New classes (no saved position) start next to a placed neighbour, or to the right of everything.
export function placeNew(nodes, links, pos) {
  const placed = () => nodes.filter((n) => pos[n.id]);
  nodes.filter((n) => !pos[n.id]).forEach((n, k) => {
    const nb = links.map((l) => (l.source === n.id ? l.target : l.target === n.id ? l.source : null))
      .filter((m) => m && pos[m]);
    if (nb.length) {
      const x = nb.reduce((a, m) => a + pos[m].x, 0) / nb.length;
      const y = nb.reduce((a, m) => a + pos[m].y, 0) / nb.length;
      pos[n.id] = { x: x + 230, y: y + 90 * ((k % 3) - 1) + 40 };
    } else {
      const p = placed();
      const mx = p.length ? Math.max(...p.map((m) => pos[m.id].x)) : 0;
      const my = p.length ? Math.min(...p.map((m) => pos[m.id].y)) : 0;
      pos[n.id] = { x: mx + 280, y: my + k * 80 };
    }
  });
  return pos;
}
