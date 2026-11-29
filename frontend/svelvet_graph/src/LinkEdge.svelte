<svelte:options namespace="svg" />
<!--
  One diagram link (relationship, suggestion or lineage) drawn on a Svelvet edge.
  Svelvet supplies the edge and the two nodes; this component draws its own path from card border to
  card border (so crow's-foot ends stay visible), offsets parallel links, and shows the label.
-->
<script>
  import { getContext } from "svelte";
  import { Edge } from "svelvet";
  import { linkMap, selection, pal, showLabels, highlight, linkClick } from "./stores.js";

  const edge = getContext("edge");
  const idx = Number((/^A-s(\d+)\//.exec(edge.source.id) || [])[1]);
  const sNode = edge.source.node, tNode = edge.target.node;
  const sPos = sNode.position, tPos = tNode.position;
  const sW = sNode.dimensions.width, sH = sNode.dimensions.height;
  const tW = tNode.dimensions.width, tH = tNode.dimensions.height;

  $: link = $linkMap.get(idx);
  $: p = $pal;

  // point where the ray from the card centre toward (tx, ty) leaves the card
  function border(cx, cy, w, h, tx, ty, pad) {
    const dx = tx - cx, dy = ty - cy;
    if (!dx && !dy) return { x: cx, y: cy };
    const hw = w / 2 + pad, hh = h / 2 + pad;
    const s = Math.min(dx ? hw / Math.abs(dx) : Infinity, dy ? hh / Math.abs(dy) : Infinity);
    return { x: cx + dx * s, y: cy + dy * s };
  }

  $: geo = (() => {
    if (!link) return null;
    const a = { x: $sPos.x + $sW / 2, y: $sPos.y + $sH / 2 };
    const b = { x: $tPos.x + $tW / 2, y: $tPos.y + $tH / 2 };
    if (sNode === tNode) {               // self relationship (e.g. employee -> manager): loop off the corner
      const x0 = $sPos.x + $sW, y0 = $sPos.y;
      const r = 26 + 10 * (link.off || 0);
      const p1 = { x: x0 - 22, y: y0 }, p2 = { x: x0, y: y0 + 18 };
      return { d: `M ${p1.x} ${p1.y} C ${p1.x} ${y0 - r * 1.6}, ${x0 + r * 1.6} ${p2.y}, ${p2.x} ${p2.y}`,
               lx: x0 + r * 0.7, ly: y0 - r * 0.7 };
    }
    const dx = b.x - a.x, dy = b.y - a.y, len = Math.hypot(dx, dy) || 1;
    const off = (link.off || 0) * 34;
    const c = { x: (a.x + b.x) / 2 - (dy / len) * off, y: (a.y + b.y) / 2 + (dx / len) * off };
    const aim1 = off ? c : b, aim2 = off ? c : a;
    const p1 = border(a.x, a.y, $sW, $sH, aim1.x, aim1.y, 2);
    const p2 = border(b.x, b.y, $tW, $tH, aim2.x, aim2.y, 2);
    const d = off ? `M ${p1.x} ${p1.y} Q ${c.x} ${c.y} ${p2.x} ${p2.y}` : `M ${p1.x} ${p1.y} L ${p2.x} ${p2.y}`;
    const lx = off ? 0.25 * p1.x + 0.5 * c.x + 0.25 * p2.x : (p1.x + p2.x) / 2;
    const ly = off ? 0.25 * p1.y + 0.5 * c.y + 0.25 * p2.y : (p1.y + p2.y) / 2;
    return { d, lx, ly };
  })();

  $: isSel = link && $selection && $selection.type === "link" && $selection.id === link.id;
  $: isHl = link && $highlight.has(link.id);
  $: dim = link && $highlight.size > 0 && !isHl && !isSel;
  $: tone = isSel ? "sel" : isHl ? "hl" : link ? (link.kind === "rel" ? "edge" : link.kind) : "edge";
  $: color = p ? { sel: p.sel, hl: p.accent, edge: p.edge, sug: p.sug, lin: p.lin }[tone] : "#888";
  $: mStart = link && link.kind === "rel" ? ((link.card === "N:1" || link.card === "N:M") ? "many" : "one") : null;
  $: mEnd = link ? (link.kind !== "rel" ? "arrow" : link.card === "N:M" ? "many" : "one") : null;
  $: text = link ? String(link.label || "") : "";
  $: tw = Math.min(220, text.length * 5.9 + 14);

  function click(e) {
    e.stopPropagation();
    e.preventDefault();
    if (link) $linkClick(link);
  }
</script>

<Edge {edge}>
  {#if geo && link}
    <g class="lk {link.kind}" class:dim style="--c:{color}">
      <path class="line" d={geo.d} stroke={color}
            stroke-width={isSel ? 3 : isHl ? 2.4 : link.kind === "lin" ? 2.1 : 1.7}
            stroke-dasharray={link.kind === "sug" ? "7 5" : link.kind === "lin" ? "2 6" : null}
            marker-start={mStart ? `url(#sv-${mStart}-${tone})` : null}
            marker-end={mEnd ? `url(#sv-${mEnd}-${tone})` : null} />
      <path class="hit" d={geo.d} on:mousedown={click} role="presentation">
        <title>{link.cardText || link.kind}: {link.join || ""}{link.evidence && link.evidence.length ? "\n" + link.evidence.join("\n") : ""}</title>
      </path>
      {#if $showLabels && text}
        <g class="lbl" transform="translate({geo.lx},{geo.ly})" on:mousedown={click} role="presentation">
          <rect x={-tw / 2} y="-9" width={tw} height="18" rx="9"
                fill={p ? p.label : "#fff"} stroke={isSel ? p.sel : p ? p.labelLine : "#ccc"} />
          <text text-anchor="middle" dominant-baseline="central"
                fill={isSel || isHl ? (p ? p.text : "#000") : link.kind === "sug" ? p.sug : link.kind === "lin" ? p.lin : p ? p.sub : "#555"}
                font-weight={isSel || isHl ? 600 : 400}>{text.length > 36 ? text.slice(0, 35) + "…" : text}</text>
        </g>
      {/if}
    </g>
  {/if}
</Edge>

<style>
  .lk { transition: opacity .15s; }
  .lk.dim { opacity: .16; }
  .line { fill: none; stroke-linecap: round; pointer-events: none; }
  .lk.lin .line { animation: flow 1.1s linear infinite; }
  .hit { fill: none; stroke: transparent; stroke-width: 14; pointer-events: stroke; cursor: pointer; }
  .lbl { cursor: pointer; pointer-events: all; }
  .lbl text { font: 400 10.5px var(--font, Roboto, Arial, sans-serif); }
  @keyframes flow { to { stroke-dashoffset: -16; } }
</style>
