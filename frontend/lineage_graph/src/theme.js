// Brand palette and Streamlit-theme blending, ported from the D3 diagram so both look the same.
export const ROLE = {
  fact:      { color: "#d89f3a", glyph: "F", label: "Fact" },
  dimension: { color: "#035c7a", glyph: "D", label: "Dimension" },
  entity:    { color: "#4f5254", glyph: "E", label: "Entity" },
  bridge:    { color: "#557192", glyph: "B", label: "Bridge" },
  external:  { color: "#ababab", glyph: "↗", label: "External" }
};
const PALETTE = {
  light: { bg: "#ffffff", text: "#21262b", accent: "#ed1c24", sel: "#2b415c", hit: "#d89f3a", sug: "#b08137",
           lin: "#618045", connect: "#618045" },
  dark:  { bg: "#21262b", text: "#ffffff", accent: "#ed1c24", sel: "#54b8d9", hit: "#ffcf6b", sug: "#d89f3a",
           lin: "#809c66", connect: "#809c66" }
};
export const FONT = "Roboto,Arial,sans-serif";

function rgb(hex) {
  const m = /^#?([0-9a-f]{3}|[0-9a-f]{6})$/i.exec(String(hex || "").trim());
  if (!m) return null;
  let h = m[1];
  if (h.length === 3) h = h.split("").map((c) => c + c).join("");
  return [0, 2, 4].map((i) => parseInt(h.slice(i, i + 2), 16));
}
export function mix(a, b, t) {
  const x = rgb(a), y = rgb(b);
  if (!x || !y) return a;
  return "#" + x.map((v, i) => Math.round(v + (y[i] - v) * t).toString(16).padStart(2, "0")).join("");
}
function lum(hex) {
  const c = rgb(hex);
  if (!c) return 0.5;
  const f = (v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); };
  return 0.2126 * f(c[0]) + 0.7152 * f(c[1]) + 0.0722 * f(c[2]);
}
function contrast(a, b) { const x = lum(a), y = lum(b); return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05); }
export function glyphInk(fill) {
  return contrast(fill, "#ffffff") >= contrast(fill, "#21262b") ? "#ffffff" : "#21262b";
}

export function themedPalette(theme, dark) {
  const base = dark ? PALETTE.dark : PALETTE.light;
  const t = theme || {};
  const bg = rgb(t.backgroundColor) ? t.backgroundColor : base.bg;
  const fg = rgb(t.textColor) ? t.textColor : base.text;
  const panel = rgb(t.secondaryBackgroundColor) ? t.secondaryBackgroundColor : (dark ? "#000000" : "#f2f3f3");
  const accent = rgb(t.primaryColor) ? t.primaryColor : base.accent;
  return Object.assign({}, base, {
    dark, bg, text: fg, accent, panel,
    card: dark ? mix(bg, fg, 0.07) : mix(bg, "#ffffff", 0.7),
    cardLine: mix(bg, fg, dark ? 0.22 : 0.2),
    sub: mix(fg, bg, dark ? 0.35 : 0.38),
    edge: mix(fg, bg, dark ? 0.42 : 0.48),
    grid: mix(bg, fg, dark ? 0.16 : 0.14),
    label: dark ? mix(bg, fg, 0.04) : mix(bg, "#ffffff", 0.7),
    labelLine: mix(bg, fg, dark ? 0.2 : 0.16),
    line: mix(bg, fg, dark ? 0.24 : 0.17),
    chip: mix(bg, accent, dark ? 0.22 : 0.14),
    onAccent: lum(accent) > 0.45 ? "#000000" : "#ffffff",
    shadow: dark ? "rgba(0,0,0,0.55)" : "rgba(0,0,0,0.14)"
  });
}

// CSS variables for the toolbar and for Svelvet's own theme hooks (background, minimap, controls)
export function cssVars(p) {
  const v = {
    "--bg": p.bg, "--fg": p.text, "--muted": p.sub, "--line": p.line, "--panel": p.panel, "--accent": p.accent,
    "--chip": p.chip, "--on-accent": p.onAccent, "--font": FONT, "--card": p.card, "--card-line": p.cardLine,
    "--sel": p.sel, "--hit": p.hit, "--connect": p.connect, "--shadow": p.shadow,
    "--background-color": p.bg, "--dot-color": p.grid, "--text-color": p.text,
    "--minimap-background-color": p.panel, "--minimap-node-color": p.cardLine, "--minimap-border": p.line,
    "--controls-background-color": p.panel, "--controls-text-color": p.text,
    "--selection-box-color": p.accent, "--node-selection-color": "transparent",
    "--edge-color": p.edge, "--anchor-color": "transparent", "--anchor-border-color": "transparent"
  };
  return Object.entries(v).map(([k, x]) => `${k}:${x}`).join(";");
}
