import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import { CITY_GEO } from "../public/geo.js";

const EXPECTED_COUNT = {
  lyon: 16, paris: 28, marseille: 17, nice: 4, toulouse: 6, bordeaux: 6,
  lille: 5, nantes: 5, montpellier: 5, strasbourg: 5, rennes: 5, grenoble: 5,
};

test("every expected city has a map", () => {
  assert.deepEqual(Object.keys(CITY_GEO).sort(), Object.keys(EXPECTED_COUNT).sort());
});

for (const [city, n] of Object.entries(EXPECTED_COUNT)) {
  test(`${city} has exactly the ${n} expected areas`, () => {
    assert.equal(Object.keys(CITY_GEO[city].areas).length, n);
  });
  test(`${city}: paths are valid SVG path strings`, () => {
    for (const [k, g] of Object.entries(CITY_GEO[city].areas)) {
      assert.equal(typeof g.name, "string", k);
      assert.match(g.path, /^M[\d.\s,LMZ-]+Z$/, k);
    }
  });
  test(`${city}: label points are inside the viewBox`, () => {
    const [, , W, H] = CITY_GEO[city].viewBox.split(" ").map(Number);
    for (const [k, g] of Object.entries(CITY_GEO[city].areas)) {
      assert.ok(Number.isFinite(g.cx) && g.cx > 0 && g.cx < W, k);
      assert.ok(Number.isFinite(g.cy) && g.cy > 0 && g.cy < H, k);
    }
  });
}

test("geo.js stays a reasonable size for 12 cities' worth of outlines", () => {
  assert.ok(fs.statSync(new URL("../public/geo.js", import.meta.url)).size < 150 * 1024);
});
