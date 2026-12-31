// Pure orchestration. No browser, network, credentials, or filesystem access.
const stops = new Set(["captcha", "limited", "denied", "login", "unknown"]);
const outcomes = new Set(["ok", "missing", "transient", ...stops]);

// One queue per marketplace. Use only the fresh check-links plan for this run.
export function amazonQueue(site, rows, { capacity = 2, checkpoint } = {}) {
  if (![1, 2, 3].includes(capacity) || !site || !Array.isArray(rows))
    throw new Error("Invalid site or capacity");
  const keys = new Set(rows.map(r => r.asin));
  if (rows.length !== keys.size || rows.some(r => !/^[A-Z0-9]{10}$/.test(r.asin)))
    throw new Error("Expected distinct ASINs");
  if (checkpoint && checkpoint.site !== site) throw new Error("Different marketplace");
  const records = new Map();
  for (const item of checkpoint?.records ?? []) {
    if (!["ok", "missing"].includes(item.status) || (item.status === "ok" && !item.data))
      throw new Error("Invalid checkpoint record");
    if (keys.has(item.asin)) records.set(item.asin, item);
  }
  const retries = new Set(checkpoint?.retries ?? []);
  let paused = checkpoint?.paused ?? null;
  let challenged = checkpoint?.challenged ?? false;
  let limited = checkpoint?.limited ?? false;
  let width = checkpoint ? 1 : Math.min(capacity, 2);
  let stable = 0;
  let busy = false;
  const pending = () => rows.filter(r => !records.has(r.asin))
    .sort((a, b) => Number(retries.has(a.asin)) - Number(retries.has(b.asin)));
  const snapshot = () => ({
    site, paused, challenged, limited, width, records: [...records.values()],
    pending: pending().map(row => row.asin), retries: [...retries],
  });
  // Only resume after manual verification of the original public page, or
  // after an explicit site cooldown has expired. Never auto-dismiss a stop.
  function resume(reason) {
    if (busy || !paused || paused !== reason || !["captcha", "limited"].includes(reason))
      throw new Error("Cannot resume this queue");
    paused = null;
    width = 1;
    stable = 0;
  }
  async function next(read) {
    if (busy || paused) throw new Error("Queue busy or paused");
    const queue = pending();
    const firstRetry = queue.findIndex(r => retries.has(r.asin));
    const batch = queue.slice(0, firstRetry < 0 ? width : Math.min(width, firstRetry || 1));
    if (!batch.length) return snapshot();
    busy = true;
    try {
      const results = await Promise.allSettled(batch.map(async (row, slot) => {
        const result = await read(row, slot);
        if (!outcomes.has(result?.status)) return { status: "unknown" };
        if (result.status === "ok" && (result.site !== site || result.asin !== row.asin || !result.data))
          return { status: "missing" };
        return result;
      }));
      const issues = new Set();
      for (const [i, settled] of results.entries()) {
        const { asin } = batch[i];
        const value = settled.status === "fulfilled" ? settled.value : { status: "unknown" };
        const { status } = value;
        if (status !== "ok") issues.add(status);
        if (!stops.has(status)) {
          // Transient failures go to the end, with one serial retry at most.
          if (status === "transient" && !retries.has(asin)) {
            retries.add(asin);
          } else {
            retries.delete(asin);
            records.set(asin, status === "ok" ? { asin, status, data: value.data } : { asin, status: "missing" });
          }
        }
      }
      // A sibling request may have encountered a stricter restriction.
      paused = ["denied", "login", "unknown", "captcha", "limited"].find(s => issues.has(s)) ?? null;
      if (issues.has("captcha")) {
        if (issues.has("limited") && paused === "captcha") paused = "mixed";
        if (challenged && paused === "captcha") paused = "repeated";
        challenged = true;
      }
      if (issues.has("limited")) {
        if (limited && paused === "limited") paused = "repeated";
        limited = true;
      }
      if (issues.size) {
        width = 1;
        stable = 0;
      } else if (++stable >= 2) {
        width = Math.min(capacity, width + 1);
        stable = 0;
      }
      return snapshot();
    } finally {
      busy = false;
    }
  }
  return { next, resume, snapshot };
}

// Keep an explicit key for every operation even on partial failure.
export async function runPairs(jobs, execute) {
  const ids = jobs.map(job => job.id);
  if (ids.some(id => typeof id !== "string" || !id.trim()) || new Set(ids).size !== jobs.length)
    throw new Error("Missing or duplicate job id");
  const results = [];
  for (let i = 0; i < jobs.length; i += 2) {
    const settled = await Promise.allSettled(jobs.slice(i, i + 2).map(async job => execute(job)));
    for (const [offset, result] of settled.entries()) {
      const id = ids[i + offset];
      const value = result.status === "fulfilled" ? result.value : null;
      results.push(value?.id === id && typeof value.ok === "boolean" ? value : { id, ok: false, stop: true });
    }
    if (results.slice(-settled.length).some(r => r.stop)) break;
  }
  return { results, pending: ids.slice(results.length) };
}

export function timer(clock = Date.now) {
  const spans = [];
  async function measure(stage, task) {
    const start = clock();
    try {
      return await task();
    } finally {
      spans.push([stage, start, clock()]);
    }
  }
  return { spans, measure, report: () => timings(spans) };
}

// Union of wall-clock spans avoids double counting overlapping stages.
export function timings(spans) {
  const stages = new Map();
  for (const [stage, start, end] of spans) {
    if (!stage || !Number.isFinite(start) || !Number.isFinite(end) || start > end)
      throw new Error("Invalid time span");
    if (!stages.has(stage)) stages.set(stage, []);
    stages.get(stage).push([start, end]);
  }
  function duration(intervals) {
    let last = -Infinity, total = 0;
    for (const [start, end] of intervals.sort((a, b) => a[0] - b[0])) {
      total += Math.max(0, end - Math.max(start, last));
      last = Math.max(last, end);
    }
    return total;
  }
  return {
    activeMs: duration([...stages.values()].flat()),
    stagesMs: Object.fromEntries([...stages].map(([key, intervals]) => [key, duration(intervals)])),
  };
}
