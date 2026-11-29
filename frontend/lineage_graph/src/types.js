// Small type glyphs, like the catalog explorer: text, whole number, decimal, date, boolean, nested, binary
export function typeGlyph(t) {
  const s = String(t || "").toLowerCase();
  if (/^(string|varchar|char|text)/.test(s)) return { g: "ᴬᴮc", c: "str" };
  if (/^(tinyint|smallint|int|integer|bigint|long|short|byte)/.test(s)) return { g: "1²3", c: "int" };
  if (/^(decimal|numeric|double|float|real)/.test(s)) return { g: ".00", c: "dec" };
  if (/^(date|timestamp|time|interval)/.test(s)) return { g: "📅", c: "date" };
  if (/^(boolean|bool)/.test(s)) return { g: "T/F", c: "bool" };
  if (/^(struct|array|map|variant|object)/.test(s)) return { g: "{ }", c: "nest" };
  if (/^(binary)/.test(s)) return { g: "01", c: "bin" };
  return { g: "·", c: "other" };
}
