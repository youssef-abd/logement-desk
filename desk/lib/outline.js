// Map outlines for any French city, built on demand from the public communes API (geo.api.gouv.fr, IGN Admin Express, Licence Ouverte Etalab).
// The same shape as public/geo.js, so the desk draws a city it has no stored map for exactly like one it has. Nothing here names a city.
const API = "https://geo.api.gouv.fr/communes";
const W = 1000, MAX_PTS = 80, NEIGHBOURS = 7;

const km = (a, b) => {
  const [x1, y1] = a, [x2, y2] = b, k = Math.cos((y1 * Math.PI) / 180);
  return Math.hypot((x2 - x1) * k, y2 - y1) * 111.2;
};

function outerRings(geom) {
  const polys = geom.type === "Polygon" ? [geom.coordinates] : geom.coordinates;
  return polys.map((p) => p[0]); // outer ring only, holes ignored
}

const project = (ring, lat0) => ring.map(([lon, lat]) => [lon * Math.cos((lat0 * Math.PI) / 180), -lat]);

function dp(pts, tol) {
  if (pts.length < 3) return pts;
  const [x1, y1] = pts[0], [x2, y2] = pts[pts.length - 1];
  const d = Math.hypot(x2 - x1, y2 - y1) || 1e-12;
  let i = 0, best = -1;
  for (let k = 1; k < pts.length - 1; k++) {
    const [x, y] = pts[k], dist = Math.abs((x2 - x1) * (y1 - y) - (x1 - x) * (y2 - y1)) / d;
    if (dist > best) { best = dist; i = k; }
  }
  if (best <= tol) return [pts[0], pts[pts.length - 1]];
  return [...dp(pts.slice(0, i + 1), tol).slice(0, -1), ...dp(pts.slice(i), tol)];
}

function dpRing(r, tol) { // split the closed ring at the point farthest from its start, then simplify both halves
  const pts = r.slice(0, -1);
  let k = 0, far = -1;
  pts.forEach((p, i) => { const d = Math.hypot(p[0] - pts[0][0], p[1] - pts[0][1]); if (d > far) { far = d; k = i; } });
  return [...dp(pts.slice(0, k + 1), tol).slice(0, -1), ...dp([...pts.slice(k), pts[0]], tol)];
}

function simplify(rings) {
  let tol = 1e-6;
  for (let n = 0; n < 200; n++, tol *= 1.15) {
    const out = rings.map((r) => dpRing(r, tol));
    if (out.reduce((s, r) => s + r.length, 0) <= MAX_PTS) return out.filter((r) => r.length >= 3);
  }
  return rings;
}

const ringArea = (r) => r.reduce((s, [x1, y1], i) => { const [x2, y2] = r[(i + 1) % r.length]; return s + (x1 * y2 - x2 * y1); }, 0) / 2;
function centroid(r) {
  let a = 0, cx = 0, cy = 0;
  r.forEach(([x1, y1], i) => { const [x2, y2] = r[(i + 1) % r.length], c = x1 * y2 - x2 * y1; a += c; cx += (x1 + x2) * c; cy += (y1 + y2) * c; });
  return a ? [cx / (3 * a), cy / (3 * a)] : r[0];
}

const fmt = (v) => v.toFixed(1).replace(/\.0$/, "");

// areas: [{ code, name, geometry }] -> { viewBox, areas: { code: { name, path, cx, cy } } }, scaled on its own
export function buildOutline(areas, lat0) {
  const shapes = areas.map((a) => ({ ...a, rings: simplify(outerRings(a.geometry).map((r) => project(r, lat0))) })).filter((a) => a.rings.length);
  if (!shapes.length) return null;
  const xs = shapes.flatMap((a) => a.rings.flat().map((p) => p[0])), ys = shapes.flatMap((a) => a.rings.flat().map((p) => p[1]));
  const x0 = Math.min(...xs), y0 = Math.min(...ys), s = W / ((Math.max(...xs) - x0) || 1e-9);
  const out = {};
  for (const a of shapes) {
    const rings = a.rings.map((r) => r.map(([x, y]) => [(x - x0) * s, (y - y0) * s]));
    const [cx, cy] = centroid(rings.reduce((m, r) => (Math.abs(ringArea(r)) > Math.abs(ringArea(m)) ? r : m)));
    out[a.code] = { name: a.name, path: rings.map((r) => "M" + r.map(([x, y]) => `${fmt(x)} ${fmt(y)}`).join("L") + "Z").join(""), cx: Math.round(cx), cy: Math.round(cy) };
  }
  return { viewBox: `0 0 ${W} ${Math.round((Math.max(...ys) - y0) * s)}`, areas: out };
}

async function getJson(url, fetchFn) {
  const r = await fetchFn(url);
  if (!r.ok) throw new Error("geo " + r.status);
  return r.json();
}

// The city and its nearest neighbouring communes (same department), each keyed by its first postal code, as the listings carry one.
export async function outlineFor(name, postal, fetchFn = fetch) {
  const q = new URLSearchParams({ nom: name, codePostal: postal, fields: "nom,code,centre,departement,codesPostaux", limit: "1" });
  const [home] = await getJson(`${API}?${q}`, fetchFn);
  if (!home || !home.centre) return null;
  const centre = home.centre.coordinates;
  const dept = new URLSearchParams({ codeDepartement: home.departement.code, fields: "nom,code,centre,codesPostaux" });
  const near = (await getJson(`${API}?${dept}`, fetchFn))
    .filter((c) => c.code !== home.code && c.centre && (c.codesPostaux || []).length)
    .sort((a, b) => km(centre, a.centre.coordinates) - km(centre, b.centre.coordinates))
    .slice(0, NEIGHBOURS);
  const used = new Set(), picked = [];
  for (const c of [home, ...near]) {
    const code = (c.codesPostaux || [])[0];
    if (!code || used.has(code)) continue; // two communes sharing a postal code could not be told apart on the desk
    used.add(code); picked.push({ code, name: c.nom, insee: c.code });
  }
  const shapes = await Promise.all(picked.map(async (p) => {
    const f = new URLSearchParams({ code: p.insee, format: "geojson", geometry: "contour", fields: "nom,code" });
    const feats = (await getJson(`${API}?${f}`, fetchFn)).features;
    return feats && feats[0] && feats[0].geometry ? { code: p.code, name: p.name, geometry: feats[0].geometry } : null;
  }));
  return buildOutline(shapes.filter(Boolean), centre[1]);
}
