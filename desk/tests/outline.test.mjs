import test from "node:test";
import assert from "node:assert/strict";
import { buildOutline, outlineFor } from "../lib/outline.js";

const square = (x, y, s = 0.02) => ({ type: "Polygon", coordinates: [[[x, y], [x + s, y], [x + s, y + s], [x, y + s], [x, y]]] });

test("buildOutline scales every area into one 1000-wide box with label points inside it", () => {
  const g = buildOutline([{ code: "92000", name: "A", geometry: square(2.1, 48.8) }, { code: "92700", name: "B", geometry: square(2.14, 48.8) }], 48.8);
  const [, , w, h] = g.viewBox.split(" ").map(Number);
  assert.equal(w, 1000);
  assert.ok(h > 0);
  for (const a of Object.values(g.areas)) {
    assert.match(a.path, /^M[\d.\s,LMZ-]+Z$/);
    assert.ok(a.cx > 0 && a.cx < w && a.cy > 0 && a.cy < h);
  }
  assert.ok(g.areas["92700"].cx > g.areas["92000"].cx); // east of A stays east
});

test("buildOutline keeps every part of a multi-part commune and returns null with nothing to draw", () => {
  const multi = { type: "MultiPolygon", coordinates: [square(2.1, 48.8).coordinates, square(2.2, 48.8).coordinates] };
  assert.equal((buildOutline([{ code: "1", name: "M", geometry: multi }], 48.8).areas["1"].path.match(/M/g) || []).length, 2);
  assert.equal(buildOutline([], 48), null);
});

test("outlineFor draws the city and its nearest neighbours, skipping one that shares a postal code", async () => {
  const list = [
    { nom: "Home", code: "H", centre: { coordinates: [2.1, 48.8] }, departement: { code: "92" }, codesPostaux: ["92000"] },
    { nom: "Near", code: "N", centre: { coordinates: [2.12, 48.8] }, codesPostaux: ["92700"] },
    { nom: "Twin", code: "T", centre: { coordinates: [2.13, 48.8] }, codesPostaux: ["92700"] },
    { nom: "Far", code: "F", centre: { coordinates: [2.9, 48.8] }, codesPostaux: ["92900"] },
  ];
  const fetchFn = async (url) => {
    const u = new URL(url), p = u.searchParams;
    if (p.get("nom")) return { ok: true, json: async () => [list[0]] };
    if (p.get("codeDepartement")) return { ok: true, json: async () => list };
    const c = list.find((x) => x.code === p.get("code"));
    return { ok: true, json: async () => ({ features: [{ geometry: square(c.centre.coordinates[0], 48.79) }] }) };
  };
  const g = await outlineFor("Home", "92000", fetchFn);
  assert.deepEqual(Object.keys(g.areas).sort(), ["92000", "92700", "92900"]);
  assert.equal(g.areas["92700"].name, "Near");
  assert.equal(await outlineFor("Nobody", "92000", async () => ({ ok: true, json: async () => [] })), null);
});
