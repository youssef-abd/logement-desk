import test from "node:test";
import assert from "node:assert/strict";
import { fakeKV } from "./helpers.mjs";
import { cleanStatus } from "../lib/leboncoin-status.js";
import { onRequest } from "../functions/api/leboncoin-status.js";

const env = (kv) => ({ DESK: kv, API_TOKEN: "owner", PUSH_TOKEN: "pusher" });
const req = (method, token, body, header = "x-token") => ({ request: new Request("https://d.test/api/leboncoin-status", { method, headers: token ? { [header]: token, "content-type": "application/json" } : { "content-type": "application/json" }, body: body === undefined ? undefined : JSON.stringify(body) }) });

test("cleanStatus accepts a known state and sane fields, rejects the rest", () => {
  assert.deepEqual(cleanStatus({ state: "ok", at: "2026-12-19T10:00:00Z", fetched: 35, kept: 20, new: 2 }),
    { state: "ok", at: "2026-12-19T10:00:00Z", fetched: 35, kept: 20, new: 2, message: null });
  assert.ok(typeof cleanStatus({ state: "ok" }).at === "string" && cleanStatus({ state: "ok" }).at.length > 0); // no "at" given: falls back to now
  assert.equal(cleanStatus({ state: "weird" }), null);
  assert.equal(cleanStatus(null), null);
  assert.equal(cleanStatus({ state: "error", message: "x".repeat(300) }).message.length, 200);
});

test("GET needs the owner (or the code switched off), POST needs the push token, strangers get nothing either way", async () => {
  const kv = fakeKV();
  assert.equal((await onRequest({ ...req("GET"), env: env(kv) })).status, 401);
  const put = await onRequest({ ...req("POST", "pusher", { state: "running" }, "x-push-token"), env: env(kv) });
  assert.deepEqual(await put.json(), { ok: true });
  const got = await onRequest({ ...req("GET", "owner"), env: env(kv) });
  assert.equal((await got.json()).status.state, "running");
  assert.equal((await onRequest({ ...req("POST", "owner", { state: "ok" }), env: env(kv) })).status, 401); // the owner's own token does not push
  assert.equal((await onRequest({ ...req("POST", "pusher", { state: "nope" }, "x-push-token"), env: env(kv) })).status, 400);
});

test("with auth_off set, GET opens up the same as the other harmless reads", async () => {
  const kv = fakeKV();
  await kv.put("auth_off", "1");
  assert.equal((await onRequest({ ...req("GET"), env: env(kv) })).status, 200);
});
