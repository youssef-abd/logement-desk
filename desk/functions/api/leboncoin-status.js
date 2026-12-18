import { canUse, isPusher, json } from "../../lib/auth.js";
import { cleanStatus } from "../../lib/leboncoin-status.js";

// GET: the desk reads the PC script's last reported status, to show instead of a console window.
// POST: the PC script (leboncoin_pc.py) reports its own progress, with the same push token the cloud run uses.
export async function onRequest({ request, env }) {
  if (request.method === "GET") {
    if (!(await canUse(request, env))) return json({ error: "unauthorized" }, 401);
    return json({ status: (await env.DESK.get("leboncoin_pc_status", "json")) || null });
  }
  if (request.method !== "POST") return json({ error: "method" }, 405);
  if (!isPusher(request, env)) return json({ error: "unauthorized" }, 401);
  let b;
  try { b = await request.json(); } catch (e) { return json({ error: "bad json" }, 400); }
  const status = cleanStatus(b);
  if (!status) return json({ error: "bad input" }, 400);
  await env.DESK.put("leboncoin_pc_status", JSON.stringify(status));
  return json({ ok: true });
}
