import { canUse, json } from "../../lib/auth.js";
import { outlineFor } from "../../lib/outline.js";

// The outlines of one city and its nearest neighbours, for cities the desk has no stored map for (the page's CSP keeps the browser off the communes API).
export async function onRequestGet({ request, env }) {
  if (!(await canUse(request, env))) return json({ error: "unauthorized" }, 401);
  const u = new URL(request.url), name = (u.searchParams.get("name") || "").trim(), postal = (u.searchParams.get("postal") || "").trim();
  if (name.length < 2 || name.length > 60 || !/^\d{5}$/.test(postal)) return json({ error: "name and postal code needed" }, 400);
  let geo;
  try { geo = await outlineFor(name, postal); } catch (e) { return json({ error: "lookup failed" }, 502); }
  if (!geo) return json({ error: "unknown city" }, 404);
  const res = json(geo);
  res.headers.set("Cache-Control", "private, max-age=2592000"); // the outlines of a commune do not change
  return res;
}
