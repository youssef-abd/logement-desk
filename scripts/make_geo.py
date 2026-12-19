"""Generator for desk/public/geo.js (urban area outlines for Lyon and every other verified search city).
Source: geo.api.gouv.fr (IGN Admin Express, Licence Ouverte Etalab). Needs network."""
import json, math, urllib.request, urllib.parse
from pathlib import Path

API = "https://geo.api.gouv.fr/communes?"
LAT0, W, MAX_PTS = 45.75, 1000, 80
ARR = ["Lyon 1er"] + [f"Lyon {n}e" for n in range(2, 10)]

def arrondissements(postal_of, names):
    """{postal: (name, api_params)} for one arrondissement-divided city (Paris, Lyon, Marseille).
    postal_of(n) builds the n-th arrondissement's postal code (Lyon: 6900 + n, Paris/Marseille: a 3-digit prefix + 2-digit n)."""
    return {postal_of(n): (names[n - 1], dict(codePostal=postal_of(n), type="arrondissement-municipal")) for n in range(1, len(names) + 1)}

def commune(name, dept):
    """A plain commune (city core or suburb), looked up by name so its INSEE code and real postal code never need hand-typing."""
    q = urllib.parse.urlencode({"nom": name, "codeDepartement": dept, "fields": "nom,code,codesPostaux", "boost": "population"})
    with urllib.request.urlopen(API + q, timeout=20) as r:
        found = json.load(r)
    assert found, (name, dept)
    c = found[0]
    return c["codesPostaux"][0], (c["nom"], dict(code=c["code"]))

# Each city: {postal_code: (display_name, api_params)}. Cities with arrondissements get one area per
# arrondissement; every city also gets a handful of its real, well-known neighbouring communes, the same
# way Lyon's own map already includes Villeurbanne, Bron and the rest.
CITIES = {
    "lyon": {
        **arrondissements(lambda n: f"6900{n}", ARR),
        **{postal: (name, dict(code=insee)) for postal, insee, name in [
            ("69100", "69266", "Villeurbanne"), ("69300", "69034", "Caluire"), ("69500", "69029", "Bron"),
            ("69200", "69259", "Vénissieux"), ("69600", "69149", "Oullins"), ("69190", "69199", "Saint-Fons"),
            ("69130", "69081", "Écully")]},
    },
    "paris": {
        **arrondissements(lambda n: f"750{n:02d}", [f"Paris {n}e" if n > 1 else "Paris 1er" for n in range(1, 21)]),
        "_suburbs": ["Nanterre:92", "Argenteuil:95", "Boulogne-Billancourt:92", "Saint-Denis:93",
                     "Montreuil:93", "Vincennes:94", "Issy-les-Moulineaux:92", "Ivry-sur-Seine:94"],
    },
    "marseille": {
        **arrondissements(lambda n: f"130{n:02d}", [f"Marseille {n}e" for n in range(1, 17)]),
        "_suburbs": ["Aubagne:13"],
    },
    "nice": {"_suburbs": ["Nice:06", "Cagnes-sur-Mer:06", "Saint-Laurent-du-Var:06", "Villeneuve-Loubet:06"]},
    "toulouse": {"_suburbs": ["Toulouse:31", "Blagnac:31", "Colomiers:31", "Tournefeuille:31", "Balma:31", "Muret:31"]},
    "bordeaux": {"_suburbs": ["Bordeaux:33", "Mérignac:33", "Pessac:33", "Talence:33", "Bègles:33", "Villenave-d'Ornon:33"]},
    "lille": {"_suburbs": ["Lille:59", "Roubaix:59", "Tourcoing:59", "Villeneuve-d'Ascq:59", "Lambersart:59"]},
    "nantes": {"_suburbs": ["Nantes:44", "Rezé:44", "Saint-Herblain:44", "Orvault:44", "Saint-Sébastien-sur-Loire:44"]},
    "montpellier": {"_suburbs": ["Montpellier:34", "Castelnau-le-Lez:34", "Lattes:34", "Pérols:34", "Juvignac:34"]},
    "strasbourg": {"_suburbs": ["Strasbourg:67", "Illkirch-Graffenstaden:67", "Schiltigheim:67", "Lingolsheim:67", "Ostwald:67"]},
    "rennes": {"_suburbs": ["Rennes:35", "Cesson-Sévigné:35", "Saint-Grégoire:35", "Bruz:35", "Chantepie:35"]},
    "grenoble": {"_suburbs": ["Grenoble:38", "Saint-Martin-d'Hères:38", "Échirolles:38", "Fontaine:38", "Seyssinet-Pariset:38"]},
}

def resolve(spec):
    """Turn a city's declarative spec (arrondissements already filled in, "_suburbs" as "Name:dept" strings) into {postal: (name, params)}."""
    areas = {k: v for k, v in spec.items() if k != "_suburbs"}
    for entry in spec.get("_suburbs", []):
        name, dept = entry.split(":")
        postal, val = commune(name, dept)
        areas[postal] = val
    return areas

def fetch(params):
    q = urllib.parse.urlencode({**params, "fields": "nom,code", "format": "geojson", "geometry": "contour"})
    with urllib.request.urlopen(API + q, timeout=30) as r:
        feats = json.load(r)["features"]
    assert len(feats) == 1, (params, [f["properties"] for f in feats])
    return feats[0]

def outer_rings(geom):
    polys = [geom["coordinates"]] if geom["type"] == "Polygon" else geom["coordinates"]
    return [p[0] for p in polys]  # outer ring only, holes ignored

def project(ring):
    return [(lon * math.cos(math.radians(LAT0)), -lat) for lon, lat in ring]

def dp(pts, tol):
    if len(pts) < 3:
        return pts
    (x1, y1), (x2, y2) = pts[0], pts[-1]
    d = math.hypot(x2 - x1, y2 - y1) or 1e-12
    dists = [abs((x2 - x1) * (y1 - y) - (x1 - x) * (y2 - y1)) / d for x, y in pts[1:-1]]
    i = max(range(len(dists)), key=dists.__getitem__)
    if dists[i] <= tol:
        return [pts[0], pts[-1]]
    return dp(pts[:i + 2], tol)[:-1] + dp(pts[i + 1:], tol)

def dp_ring(r, tol):
    # split the closed ring at the point farthest from its start, then simplify both halves
    r = r[:-1]
    k = max(range(len(r)), key=lambda i: math.dist(r[0], r[i]))
    return dp(r[:k + 1], tol)[:-1] + dp(r[k:] + [r[0]], tol)

def simplify(rings):
    tol = 1e-6
    while True:
        out = [dp_ring(r, tol) for r in rings]
        if sum(len(r) for r in out) <= MAX_PTS:
            return [r for r in out if len(r) >= 3]
        tol *= 1.15

def centroid_area(r):
    return sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(r, r[1:] + r[:1])) / 2

def centroid(ring):
    a = cx = cy = 0.0
    for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1]):
        c = x1 * y2 - x2 * y1
        a += c; cx += (x1 + x2) * c; cy += (y1 + y2) * c
    return cx / (3 * a), cy / (3 * a)

def build_city(areas):
    """One city's {postal: {name, path, cx, cy}} plus its own viewBox (each city is scaled on its own, far apart cities share no coordinate space)."""
    shapes = {}
    for postal, (name, params) in areas.items():
        f = fetch(params)
        print(" ", postal, name, "<-", f["properties"])
        shapes[postal] = simplify([project(r) for r in outer_rings(f["geometry"])])
    xs = [x for rs in shapes.values() for r in rs for x, _ in r]
    ys = [y for rs in shapes.values() for r in rs for _, y in r]
    x0, y0, s = min(xs), min(ys), W / (max(xs) - min(xs))
    H = round((max(ys) - y0) * s)
    fmt = lambda v: f"{v:.1f}".rstrip("0").rstrip(".")
    geo = {}
    for postal, rings in shapes.items():
        rings = [[((x - x0) * s, (y - y0) * s) for x, y in r] for r in rings]
        path = "".join("M" + "L".join(f"{fmt(x)} {fmt(y)}" for x, y in r) + "Z" for r in rings)
        cx, cy = centroid(max(rings, key=lambda r: abs(centroid_area(r))))
        geo[postal] = f'{{ name: {json.dumps(areas[postal][0], ensure_ascii=False)}, path: "{path}", cx: {round(cx)}, cy: {round(cy)} }}'
    return f'"0 0 {W} {H}"', geo

def main():
    blocks = []
    for key, spec in CITIES.items():
        print(key)
        viewbox, geo = build_city(resolve(spec))
        body = ",\n      ".join(f'"{k}": {v}' for k, v in geo.items())
        blocks.append(f'  {key}: {{\n    viewBox: {viewbox},\n    areas: {{\n      {body}\n    }},\n  }}')
    Path(__file__).resolve().parent.parent.joinpath("desk/public/geo.js").write_text(
        "// Urban area outlines, one set per searchable city. Source: geo.api.gouv.fr (IGN Admin Express, Licence Ouverte Etalab). "
        "Generated by scripts/make_geo.py: do not edit by hand.\n"
        "export const CITY_GEO = {\n" + ",\n".join(blocks) + "\n};\n", encoding="utf-8")

if __name__ == "__main__":
    main()
