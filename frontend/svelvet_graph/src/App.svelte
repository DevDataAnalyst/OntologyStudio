<!--
  Ontology network diagram drawn with Svelvet (https://svelvet.mintlify.app).
  Same Streamlit arguments and edit events as the D3 diagram in components/ontology_graph, so
  modules/graph_component.handle_event works unchanged:
    args   : graph {nodes, links}, positions {id: {x, y}} (card centres), height, dark, message, selected
    events : positions, select, connect, repoint, delete, accept, reject
-->
<script>
  import { onMount, tick } from "svelte";
  import { Svelvet, Node, Anchor } from "svelvet";
  import LinkEdge from "./LinkEdge.svelte";
  import { send, setFrameHeight, onRender } from "./streamlit.js";
  import { ROLE, themedPalette, cssVars, glyphInk } from "./theme.js";
  import { autoLayout, placeNew, cardSize } from "./layout.js";
  import { linkMap, selection, pal, showLabels, highlight, linkClick } from "./stores.js";

  let height = 640;
  let nodes = [], links = [];
  let byId = new Map();
  let safe = new Map();          // class id -> svelvet-safe node id ("n0", "n1", ...)
  let centres = {};              // class id -> {x, y} card centre (what Python stores)
  let tl = {};                   // class id -> {x, y} top-left, bound to the Svelvet nodes
  let lastSent = "";
  let structSig = "", themeSig = "";
  let svKey = 0;                 // bump to rebuild the Svelvet canvas (new data, relayout, theme)
  let first = true;
  let direction = "LR";
  let mode = "select";           // select | connect | repoint-target | repoint-source
  let pendingSource = null;
  let status = "Ready";
  let query = "";
  let show = { rel: true, sug: true, lin: true };
  let legendOpen = true;
  let legendAuto = true;         // collapse the legend once on short diagrams, then leave it to the user
  let p = themedPalette(null, false);
  pal.set(p);

  // ---------------------------------------------------------------- incoming render
  onMount(() => onRender(render));

  function render(args, theme) {
    height = args.height || 640;
    setFrameHeight(height + 2);
    if (legendAuto) { legendAuto = false; legendOpen = height >= 560; }
    const dark = theme && (theme.base === "dark" || theme.base === "light") ? theme.base === "dark" : !!args.dark;
    const tsig = JSON.stringify([dark, theme || null]);
    let rebuild = false;
    if (tsig !== themeSig) { themeSig = tsig; p = themedPalette(theme, dark); pal.set(p); rebuild = themeSig !== "" && svKey > 0; }

    const g = args.graph || { nodes: [], links: [] };
    const pos = args.positions || {};
    const ns = g.nodes || [];
    const ids = new Set(ns.map((n) => n.id));
    const ls = (g.links || []).filter((l) => ids.has(l.source) && ids.has(l.target));
    const sig = JSON.stringify([ns.map((n) => [n.id, n.label, n.role, n.rows, n.cols, n.measures]),
                                ls.map((l) => [l.id, l.source, l.target, l.label, l.card])]);
    if (sig !== structSig) {
      structSig = sig;
      nodes = ns;
      byId = new Map(ns.map((n) => [n.id, n]));
      safe = new Map(ns.map((n, i) => [n.id, "n" + i]));
      links = offsets(ls);
      // positions: keep what is on screen, then what Python saved, then lay out
      const next = {};
      ns.forEach((n) => {
        const c = centres[n.id] || pos[n.id];
        if (c && isFinite(c.x) && isFinite(c.y)) next[n.id] = { x: +c.x, y: +c.y };
      });
      const missing = ns.filter((n) => !next[n.id]).length;
      if (first && ns.length && missing > ns.length / 2) centres = autoLayout(ns, ls, direction);
      else centres = placeNew(ns, ls, next);
      first = false;
      syncTopLeft();
      rebuild = true;
    }
    linkMap.set(new Map(links.map((l, i) => [i, l])));

    const s = args.selected || {};
    if (s.kind === "node" && byId.has(s.id)) selection.set({ type: "node", id: s.id });
    else if (s.kind === "edge" && links.some((l) => l.id === s.id)) selection.set({ type: "link", id: s.id });
    else if (!s.kind) selection.set(null);
    if (args.message) status = args.message;
    if (rebuild) svKey += 1;
  }

  // parallel links between the same two classes fan out (off = -1, 0, 1, ...)
  function offsets(ls) {
    const groups = new Map();
    ls.forEach((l) => {
      const k = [l.source, l.target].sort().join("\u0000");
      if (!groups.has(k)) groups.set(k, []);
      groups.get(k).push(l);
    });
    const out = ls.map((l) => Object.assign({}, l));
    const byLink = new Map(ls.map((l, i) => [l, out[i]]));
    groups.forEach((g) => {
      const n = g.length;
      g.forEach((l, i) => {
        let off = n === 1 ? 0 : i - (n - 1) / 2;
        if (l.source > l.target) off = -off;     // same visual side regardless of direction
        byLink.get(l).off = l.source === l.target ? i : off;
      });
    });
    return out;
  }

  function syncTopLeft() {
    const t = {};
    nodes.forEach((n) => {
      const s = cardSize(n), c = centres[n.id];
      t[n.id] = { x: Math.round(c.x - s.w / 2), y: Math.round(c.y - s.h / 2) };
    });
    tl = t;
    lastSent = JSON.stringify(centres);
  }

  // ---------------------------------------------------------------- outgoing events
  function readCentres() {
    const out = {};
    nodes.forEach((n) => {
      const s = cardSize(n), t = tl[n.id];
      if (t) out[n.id] = { x: Math.round(t.x + s.w / 2), y: Math.round(t.y + s.h / 2) };
    });
    return out;
  }
  function flushPositions() {
    const c = readCentres();
    const sig = JSON.stringify(c);
    if (sig !== lastSent && Object.keys(c).length) {
      lastSent = sig;
      centres = c;
      send({ type: "positions", positions: c });
    }
  }
  function onWindowUp() { setTimeout(flushPositions, 0); }

  // Svelvet fits the view once, when it mounts. Streamlit often mounts the iframe before it has its final
  // size (or inside a hidden tab), so fit again whenever the frame size really changes.
  let fittedAt = { w: 0, h: 0 };
  let resizeTimer = null;
  $: if (svKey) fittedAt = { w: window.innerWidth, h: window.innerHeight };
  function onResize() {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(() => {
      const w = window.innerWidth, h = window.innerHeight;
      if (w > 50 && h > 50 && (Math.abs(w - fittedAt.w) > 40 || Math.abs(h - fittedAt.h) > 40)) svKey += 1;
    }, 150);
  }

  function nodeClick(n) {
    if (mode === "connect") {
      if (n.role === "external") { status = "Relationships connect classes, not external lineage tables."; return; }
      if (!pendingSource) { pendingSource = n.id; status = `Connect: now click the class ${n.id} points to`; return; }
      const src = pendingSource;
      pendingSource = null;
      setMode("select");
      status = `Connecting ${src} → ${n.id} …`;
      send({ type: "connect", source: src, target: n.id });
      return;
    }
    if (mode === "repoint-target" || mode === "repoint-source") {
      const l = selLink();
      if (l && l.kind === "rel") {
        send({ type: "repoint", edge: l.pid, end: mode === "repoint-target" ? "target" : "source", node: n.id });
        status = `Repointing ${l.pid} …`;
      }
      setMode("select");
      return;
    }
    selection.set({ type: "node", id: n.id });
    send({ type: "select", kind: "node", id: n.id });
  }
  linkClick.set((l) => {
    if (mode !== "select") return;
    selection.set({ type: "link", id: l.id });
    send({ type: "select", kind: "edge", id: l.id, edge_kind: l.kind, pid: l.pid || null, sid: l.sid || null });
  });
  function clearSelection() {
    if ($selection) { selection.set(null); send({ type: "select", kind: null, id: null }); }
  }

  function onCanvasDown(e) {    // a click on empty canvas clears the selection
    const t = e.target;
    if (t && t.closest && t.closest(".svelvet-node, .hit, .lbl, .controls-wrapper, .minimap-wrapper")) return;
    if (mode === "select") clearSelection();
  }
  function setMode(m) {
    mode = m;
    if (m !== "connect") pendingSource = null;
    status = m === "connect" ? "Connect: click the class that holds the key, then the class it points to"
      : m === "repoint-target" ? "Click the new target class"
      : m === "repoint-source" ? "Click the new source class" : status;
  }
  function selLink() {
    const s = $selection;
    return s && s.type === "link" ? links.find((l) => l.id === s.id) : null;
  }
  $: sl = $selection && $selection.type === "link" ? links.find((l) => l.id === $selection.id) : null;

  function relayout() {
    centres = autoLayout(nodes, links, direction);
    syncTopLeft();
    lastSent = "";
    flushPositions();
    svKey += 1;
    status = "Re-laid out";
  }
  function fit() { svKey += 1; }

  // Zoom-to-fit, computed here (Svelvet's own fitView keeps a wide 20% margin, which makes small
  // models hard to read). Same transform model as Svelvet: origin at the canvas centre.
  let stageEl;
  function fitFor() {
    const W = stageEl ? stageEl.clientWidth : window.innerWidth;
    const H = stageEl ? stageEl.clientHeight : window.innerHeight;
    let l = Infinity, t = Infinity, r = -Infinity, b = -Infinity;
    nodes.forEach((n) => {
      const q = tl[n.id], s = cardSize(n);
      if (!q) return;
      l = Math.min(l, q.x); t = Math.min(t, q.y); r = Math.max(r, q.x + s.w); b = Math.max(b, q.y + s.h);
    });
    if (!isFinite(l) || W < 50 || H < 50) return { zoom: 1, translation: { x: 0, y: 0 } };
    const padX = 40, padTop = 46, padBottom = 40;      // room for the status chip and the controls
    const k = Math.max(0.2, Math.min(1.1, (W - 2 * padX) / (r - l), (H - padTop - padBottom) / (b - t)));
    const cx = (l + r) / 2, cy = (t + b) / 2;
    const vx = W / 2, vy = padTop + (H - padTop - padBottom) / 2;
    // screen = C + T + k * (p - C)  =>  T = (v - C) - k * (p - C)
    return { zoom: k, translation: { x: vx - W / 2 - k * (cx - W / 2), y: vy - H / 2 - k * (cy - H / 2) } };
  }
  $: view = svKey >= 0 && stageEl ? fitFor() : { zoom: 1, translation: { x: 0, y: 0 } };

  function onKey(e) {
    if (e.target && /INPUT|SELECT|TEXTAREA/.test(e.target.tagName)) return;
    if (e.key === "Escape") { setMode("select"); clearSelection(); }
    if (e.key === "Delete" && sl && sl.kind === "rel") { send({ type: "delete", edge: sl.pid }); status = `Deleting ${sl.pid} …`; }
  }

  // ---------------------------------------------------------------- derived view state
  $: visible = links.map((l, i) => ({ l, i })).filter(({ l }) => show[l.kind] !== false);
  $: outBy = (() => { const m = new Map(); visible.forEach((v) => { const k = v.l.source; if (!m.has(k)) m.set(k, []); m.get(k).push(v); }); return m; })();
  $: inBy = (() => { const m = new Map(); visible.forEach((v) => { const k = v.l.target; if (!m.has(k)) m.set(k, []); m.get(k).push(v); }); return m; })();
  $: visSig = JSON.stringify(show);
  $: hits = query.trim() ? nodes.filter((n) => (n.label + " " + n.id + " " + (n.table || "")).toLowerCase()
                                         .includes(query.trim().toLowerCase())).map((n) => n.id) : [];
  $: hitSet = new Set(hits);
  $: focus = $selection && $selection.type === "node" ? $selection.id : null;
  $: highlight.set(new Set(focus ? links.filter((l) => l.source === focus || l.target === focus).map((l) => l.id) : []));
  $: neighbours = focus ? new Set(links.filter((l) => l.source === focus || l.target === focus)
                                       .flatMap((l) => [l.source, l.target])) : null;

  function sub(n) {
    if (n.role === "external") return "";
    const parts = [];
    if (n.rows != null) parts.push(fmt(n.rows) + " rows");
    parts.push((n.cols || 0) + " cols");
    if (n.measures) parts.push(n.measures + " measures");
    if (n.metrics) parts.push(n.metrics + " metrics");
    return parts.join(" · ");
  }
  function fmt(n) {
    n = Number(n);
    if (isNaN(n)) return "?";
    if (n >= 1e9) return (n / 1e9).toFixed(n >= 1e10 ? 0 : 1) + "B";
    if (n >= 1e6) return (n / 1e6).toFixed(n >= 1e7 ? 0 : 1) + "M";
    if (n >= 1e3) return (n / 1e3).toFixed(n >= 1e4 ? 0 : 1) + "K";
    return String(n);
  }
  function tip(n) {
    const lines = [n.full || n.id];
    if (n.table) lines.push(n.table);
    if (n.desc) lines.push(n.desc);
    if (n.columns && n.columns.length) lines.push("Columns: " + n.columns.map((c) => c.n).join(", "));
    return lines.join("\n");
  }
  const MARKS = {
    many: { d: "M-14,0L0,-6.5M-14,0L0,0M-14,0L0,6.5", solid: false },
    one: { d: "M-8,-6V6M-13,0H0", solid: false },
    arrow: { d: "M-11,-5L0,0L-11,5Z", solid: true }
  };
  $: tones = { edge: p.edge, hl: p.accent, sel: p.sel, sug: p.sug, lin: p.lin };
</script>

<svelte:window on:mouseup={onWindowUp} on:keydown={onKey} on:resize={onResize} />

<!-- crow's-foot / bar / arrow markers shared by every edge (url(#…) resolves document-wide) -->
<svg width="0" height="0" style="position:absolute" aria-hidden="true">
  <defs>
    {#each Object.entries(tones) as [tn, col]}
      {#each Object.entries(MARKS) as [mn, m]}
        <marker id="sv-{mn}-{tn}" viewBox="-15 -8 16 16" refX="0" refY="0" markerWidth="16" markerHeight="16"
                markerUnits="userSpaceOnUse" orient="auto-start-reverse">
          <path d={m.d} stroke={col} stroke-width="1.6" stroke-linejoin="round" fill={m.solid ? col : "none"} />
        </marker>
      {/each}
    {/each}
  </defs>
</svg>

<div id="wrap" class:dark={p.dark} style="{cssVars(p)};height:{height}px">
  <div id="bar">
    <div class="grp">
      <button class:on={mode === "select"} on:click={() => setMode("select")} title="Select, drag and inspect (Esc)">Select</button>
      <button class:on={mode === "connect"} on:click={() => setMode("connect")}
              title="Click the class holding the key, then the class it points to">＋ Connect</button>
    </div>
    <div class="grp">
      <button disabled={!sl || sl.kind !== "rel"} class:on={mode === "repoint-target"}
              on:click={() => setMode("repoint-target")} title="Then click the new target class">Repoint target</button>
      <button disabled={!sl || sl.kind !== "rel"} class:on={mode === "repoint-source"}
              on:click={() => setMode("repoint-source")} title="Then click the new source class">Repoint source</button>
      <button disabled={!sl || sl.kind !== "rel"} title="Delete the selected relationship (Del)"
              on:click={() => { send({ type: "delete", edge: sl.pid }); status = `Deleting ${sl.pid} …`; }}>Delete</button>
      <button disabled={!sl || sl.kind !== "sug"} title="Accept the selected suggestion"
              on:click={() => { send({ type: "accept", sid: sl.sid }); status = "Accepting suggestion …"; }}>✓ Accept</button>
      <button disabled={!sl || sl.kind !== "sug"} title="Reject the selected suggestion"
              on:click={() => { send({ type: "reject", sid: sl.sid }); status = "Rejecting suggestion …"; }}>✕ Reject</button>
    </div>
    <div class="grp">
      <select bind:value={direction} title="Auto-layout direction (dagre)">
        <option value="LR">Layered → </option>
        <option value="TB">Layered ↓</option>
      </select>
      <button on:click={relayout} title="Run the auto-layout again">Re-layout</button>
      <button on:click={fit} title="Fit to screen">Fit</button>
    </div>
    <div class="grp">
      <input type="search" placeholder="Find class…" bind:value={query} />
      <span class="hits">{query.trim() ? `${hits.length} found` : ""}</span>
    </div>
    <div class="grp">
      <label class="tg"><input type="checkbox" bind:checked={show.rel} />Relationships</label>
      <label class="tg"><input type="checkbox" bind:checked={show.sug} />Suggestions</label>
      <label class="tg"><input type="checkbox" bind:checked={show.lin} />Lineage</label>
      <label class="tg"><input type="checkbox" bind:checked={$showLabels} />Labels</label>
    </div>
  </div>

  <div id="stage" bind:this={stageEl}>
    {#if nodes.length}
      <div class="canvas" on:mousedown={onCanvasDown} role="presentation">
      {#key `${svKey}|${visSig}`}
        <Svelvet id={"onto-" + svKey + "-" + visSig.length} zoom={view.zoom} translation={view.translation}
                 minimap controls editable={false}
                 theme={p.dark ? "dark" : "light"} edge={LinkEdge} disableSelection>
          {#each nodes as n (n.id)}
            {@const role = ROLE[n.role] || ROLE.entity}
            {@const size = cardSize(n)}
            <Node id={safe.get(n.id)} bind:position={tl[n.id]} width={size.w} height={size.h}
                  editable={false} on:nodeReleased={() => nodeClick(n)}>
              <div class="card" class:external={n.role === "external"}
                   class:sel={focus === n.id} class:hit={hitSet.has(n.id)} class:pending={pendingSource === n.id}
                   class:dim={(neighbours && !neighbours.has(n.id)) || (hits.length && !hitSet.has(n.id))}
                   style="width:{size.w}px;height:{size.h}px" title={tip(n)}>
                {#if n.role !== "external"}
                  <span class="badge" style="background:{role.color};color:{glyphInk(role.color)}">{role.glyph}</span>
                {/if}
                <div class="txt">
                  <div class="title">{n.label}</div>
                  {#if sub(n)}<div class="sub">{sub(n)}</div>{/if}
                </div>
                <div class="anchors">
                  {#each outBy.get(n.id) || [] as v (v.i)}
                    <Anchor id={"s" + v.i} output invisible locked
                            connections={[[safe.get(v.l.target), "t" + v.i]]} edge={LinkEdge} />
                  {/each}
                  {#each inBy.get(n.id) || [] as v (v.i)}
                    <Anchor id={"t" + v.i} input invisible locked />
                  {/each}
                </div>
              </div>
            </Node>
          {/each}
        </Svelvet>
      {/key}
      </div>
    {:else}
      <div class="empty">No classes to show yet.</div>
    {/if}
    <div id="status">{status}</div>
    <div id="legend" class:min={!legendOpen}>
      <div class="hd" on:click={() => (legendOpen = !legendOpen)} role="presentation">Legend {legendOpen ? "▾" : "▸"}</div>
      {#if legendOpen}
        <div class="row">
          {#each Object.entries(ROLE) as [k, r]}
            <span><span class="sw" style={k === "external" ? "border:1px dashed #ababab" : `background:${r.color}`}></span>{r.label}</span>
          {/each}
        </div>
        <div class="row">
          <span><svg width="34" height="12"><path d="M2 6H32M10 1L2 6L10 11M30 1V11" stroke="currentColor" fill="none" stroke-width="1.4"/></svg>many-to-one</span>
          <span><svg width="34" height="12"><path d="M2 6H32M4 1V11M30 1V11" stroke="currentColor" fill="none" stroke-width="1.4"/></svg>one-to-one</span>
          <span><svg width="34" height="12"><path d="M2 6H32M10 1L2 6L10 11M24 1L32 6L24 11" stroke="currentColor" fill="none" stroke-width="1.4"/></svg>many-to-many</span>
        </div>
        <div class="row">
          <span><svg width="30" height="12"><path d="M2 6H28" stroke={p.sug} stroke-dasharray="5 4" stroke-width="2"/></svg>suggested</span>
          <span><svg width="30" height="12"><path d="M2 6H28" stroke={p.lin} stroke-dasharray="2 4" stroke-width="2.2" stroke-linecap="round"/></svg>lineage</span>
        </div>
      {/if}
    </div>
  </div>
</div>

<style>
  :global(html), :global(body) { margin: 0; padding: 0; }
  #wrap { display: flex; flex-direction: column; border: 1px solid var(--line); border-radius: 12px; overflow: hidden;
          background: var(--bg); color: var(--fg); font-family: var(--font); font-size: 13px; box-sizing: border-box; }
  #bar { display: flex; flex-wrap: wrap; align-items: center; gap: 5px 6px; padding: 6px 8px; background: var(--panel);
         border-bottom: 1px solid var(--line); }
  .grp { display: flex; flex-wrap: nowrap; gap: 4px; align-items: center; padding-right: 8px; border-right: 1px solid var(--line); }
  .grp:last-child { border-right: none; }
  button, select { font: inherit; color: var(--fg); background: var(--bg); border: 1px solid var(--line);
                   border-radius: 7px; padding: 3px 9px; cursor: pointer; white-space: nowrap; }
  button:hover:not(:disabled), select:hover { border-color: var(--accent); }
  button.on { background: var(--accent); color: var(--on-accent); border-color: var(--accent); }
  button:disabled { opacity: .4; cursor: default; }
  input[type=search] { font: inherit; color: var(--fg); background: var(--bg); border: 1px solid var(--line);
                       border-radius: 7px; padding: 3px 8px; width: 118px; }
  .hits { color: var(--muted); min-width: 44px; }
  .tg { display: flex; gap: 3px; align-items: center; color: var(--muted); cursor: pointer; user-select: none; }
  #stage { flex: 1; position: relative; overflow: hidden; min-height: 0; }
  #status { position: absolute; left: 10px; top: 8px; z-index: 20; background: var(--panel); color: var(--fg);
            border: 1px solid var(--line); border-radius: 8px; padding: 3px 9px; max-width: 60%; pointer-events: none;
            box-shadow: 0 1px 3px rgba(0, 0, 0, .08); }
  #legend { position: absolute; left: 52px; bottom: 10px; z-index: 20; background: var(--panel); border: 1px solid var(--line);
            border-radius: 8px; padding: 5px 9px; color: var(--muted); line-height: 1.75; font-size: 12px; }
  #legend .row { display: flex; flex-wrap: wrap; align-items: center; gap: 2px 10px; }
  #legend .sw { display: inline-block; width: 10px; height: 10px; border-radius: 3px; margin-right: 4px; vertical-align: -1px; }
  #legend svg { vertical-align: middle; margin-right: 3px; }
  #legend .hd { cursor: pointer; color: var(--fg); font-weight: 600; user-select: none; }
  .canvas { position: absolute; inset: 0; }
  .empty { position: absolute; inset: 0; display: flex; align-items: center; justify-content: center; color: var(--muted); }

  .card { position: relative; display: flex; align-items: center; gap: 9px; box-sizing: border-box; padding: 0 12px 0 10px;
          background: var(--card); border: 1.2px solid var(--card-line); border-radius: 10px; color: var(--fg);
          box-shadow: 0 2px 6px var(--shadow); cursor: pointer; transition: opacity .15s, box-shadow .15s; }
  .card.external { background: transparent; border-style: dashed; border-color: var(--muted); box-shadow: none;
                   border-radius: 16px; justify-content: center; }
  .card.external .title { font-style: italic; font-weight: 400; color: var(--muted); }
  .card.sel { box-shadow: 0 0 0 2.5px var(--sel), 0 2px 8px var(--shadow); }
  .card.hit { box-shadow: 0 0 0 3.5px var(--hit), 0 2px 8px var(--shadow); }
  .card.pending { box-shadow: 0 0 0 3px var(--connect); }
  .card.dim { opacity: .18; }
  .badge { flex: none; width: 24px; height: 24px; border-radius: 7px; display: flex; align-items: center;
           justify-content: center; font: 700 11px var(--font); }
  .txt { min-width: 0; }
  .title { font: 600 13px var(--font); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .sub { font: 400 11px var(--font); color: var(--muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; margin-top: 2px; }
  .anchors { position: absolute; left: 50%; top: 50%; width: 0; height: 0; pointer-events: none; }
  /* anchors only carry the edges: they must never catch a click meant for the card */
  .anchors :global(*) { pointer-events: none !important; }
  /* Svelvet edge layers must not swallow clicks meant for cards and the canvas; the edge hit paths opt back in */
  :global(.edges-wrapper) { pointer-events: none; }
  :global(.svelvet-wrapper) { font-family: var(--font); }
  /* the card draws its own border, shadow and selection ring */
  :global(.svelvet-node) { box-shadow: none !important; background: transparent !important; }
</style>
