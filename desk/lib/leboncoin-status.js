// What the PC script reports about its own run, so the desk can show it instead of a console window.
const STATES = new Set(["running", "ok", "blocked", "error"]);

export function cleanStatus(b) {
  if (!b || typeof b !== "object" || !STATES.has(b.state)) return null;
  const num = (v) => (typeof v === "number" && Number.isFinite(v) ? v : null);
  const str = (v, n) => (typeof v === "string" ? v.slice(0, n) : null);
  return {
    state: b.state, at: str(b.at, 40) || new Date().toISOString(),
    fetched: num(b.fetched), kept: num(b.kept), new: num(b.new),
    message: str(b.message, 200),
  };
}
