import assert from "node:assert/strict";
import test from "node:test";
import { amazonQueue, runPairs, timer, timings } from "./batch.mjs";

const site = "amazon.com";
const rows = Array.from({ length: 9 }, (_, index) => ({ index, asin: "B0EXAMPLE" + index }));
const ok = ({ asin }) => ({ site, asin, status: "ok", data: { title: asin } });

test("two independent slots, then three only after stable batches", async () => {
  const q = amazonQueue(site, rows, { capacity: 3 });
  const slots = [];
  const read = (row, slot) => { slots.push(slot); return ok(row); };
  const first = q.next(read);
  await assert.rejects(q.next(read));
  assert.equal((await first).width, 2);
  assert.equal((await q.next(read)).width, 3);
  const state = await q.next(read);
  assert.deepEqual(slots, [0, 1, 0, 1, 0, 1, 2]);
  assert.equal(state.records.length, 7);
  assert.throws(() => amazonQueue(site, rows, { capacity: 4 }));
  assert.throws(() => amazonQueue(site, [rows[0], rows[0]]));
});

test("challenge pauses only this site and keeps successes across reordered inputs", async () => {
  const q = amazonQueue(site, rows);
  const state = await q.next(row => row.index ? ok(row) : { status: "captcha" });
  assert.equal(state.paused, "captcha");
  assert.equal(state.records[0].asin, rows[1].asin);
  await assert.rejects(q.next(ok));
  const checkpoint = JSON.parse(JSON.stringify(state));
  assert.throws(() => amazonQueue("amazon.de", rows, { checkpoint }));
  const resumed = amazonQueue(site, [rows[1], rows[0], rows[4]], { checkpoint });
  assert.deepEqual(resumed.snapshot().pending, [rows[0].asin, rows[4].asin]);
  assert.throws(() => resumed.resume("limited"));
  resumed.resume("captcha");
  assert.equal(resumed.snapshot().width, 1);
  const stopped = await resumed.next(() => ({ status: "captcha" }));
  assert.equal(stopped.paused, "repeated");
  assert.throws(() => resumed.resume("captcha"));
});

test("explicit limits, denials, mixed obstacles and unknown errors stop dispatch", async () => {
  for (const status of ["limited", "login", "denied", "unknown", "mixed"]) {
    const q = amazonQueue(site, rows);
    const state = await q.next(row => {
      if (status === "unknown") throw new Error("unexpected");
      if (status === "mixed") return { status: row.index ? "captcha" : "limited" };
      return { status };
    });
    assert.equal(state.paused, status);
    await assert.rejects(q.next(ok));
    if (status === "limited") {
      q.resume(status);
      assert.equal((await q.next(ok)).records.length, 1);
      assert.equal((await q.next(() => ({ status }))).paused, "repeated");
    } else assert.throws(() => q.resume(status));
  }
});

test("transients retry once at tail, even across a snapshot", async () => {
  const input = rows.slice(0, 5);
  const q = amazonQueue(site, input);
  const failed = await q.next(() => ({ status: "transient" }));
  assert.equal(failed.width, 1);
  const resumed = amazonQueue(site, input, { checkpoint: failed });
  const attempts = [];
  while (resumed.snapshot().pending.length) {
    await resumed.next((row, slot) => {
      attempts.push(row.index);
      if (row.index >= 2) return ok(row);
      assert.equal(slot, 0);
      return { status: "transient" };
    });
  }
  assert.deepEqual(attempts, [2, 3, 4, 0, 1]);
  assert.equal(resumed.snapshot().records.filter(r => r.status === "missing").length, 2);
});

test("wrong variant or marketplace is never assigned to another item", async () => {
  const q = amazonQueue(site, rows);
  const state = await q.next(row => row.index ? ok(rows[0]) : { ...ok(row), site: "amazon.de" });
  assert.deepEqual(state.records.map(r => r.status), ["missing", "missing"]);
  assert.equal(state.width, 1);
});

test("independent jobs keep route ids and isolate missing, failed and pending work", async () => {
  const jobs = ["a/ocean", "a/air", "b/ocean", "b/air", "c/ocean"].map(id => ({ id }));
  await assert.rejects(runPairs([jobs[0], jobs[0]], () => {}));
  const { results, pending } = await runPairs(jobs, async ({ id }) => {
    if (id === "a/air") return { id, ok: false };
    if (id === "b/ocean") return { id: "b/air", ok: true };
    return { id, ok: true };
  });
  assert.deepEqual(results.map(r => r.id), jobs.slice(0, 4).map(j => j.id));
  assert.deepEqual(results.map(r => r.ok), [true, false, false, true]);
  assert.deepEqual(pending, ["c/ocean"]);
  const error = await runPairs(jobs, () => { throw new Error("private detail"); });
  assert.equal(error.pending.length, 3);
  assert.equal(JSON.stringify(error).includes("private"), false);
});

test("overlaps count once, inactive gaps excluded", () => {
  const spans = [["read", 20, 30], ["read", 10, 25], ["price", 15, 35], ["write", 80, 90]];
  assert.deepEqual(timings(spans), { activeMs: 35, stagesMs: { read: 20, price: 20, write: 10 } });
  assert.throws(() => timings([["write", 9, 3]]));
});

test("timer records failures and excludes gaps between operations", async () => {
  let now = 0;
  const t = timer(() => now);
  await assert.rejects(t.measure("read", () => { now = 20; throw new Error("failure"); }));
  now = 100;
  await t.measure("read", () => { now += 5; });
  assert.equal(t.report().activeMs, 25);
});
