import { beginRequest, finishRequest, defaultCacheDir, cachePathFor, prepareCache, readCache, writeCache, invalidateCache } from './cache.mjs';
import { safeFetch } from './http-client.mjs';
export function requestOptions({ timeoutMs, allowPrivate, maxBytes, retries }) {
  return { timeoutMs, allowPrivate, maxBytes, retries };
}

export function normalizeQueries(query) {
  const list = (Array.isArray(query) ? query : [query])
    .map((q) => String(q ?? '').trim())
    .filter(Boolean);
  return [...new Set(list)];
}

export function interleaveUnique(lists, getKey, limit) {
  const seen = new Set();
  const merged = [];
  const maxLen = Math.max(0, ...lists.map((l) => l.length));
  let dupes = 0;
  for (let i = 0; i < maxLen; i++) {
    for (const list of lists) {
      if (i >= list.length) continue;
      const item = list[i];
      const key = getKey(item);
      if (key == null) continue;
      if (seen.has(key)) {
        dupes++;
        continue;
      }
      seen.add(key);
      merged.push(item);
      if (limit > 0 && merged.length >= limit) return { items: merged, dupes };
    }
  }
  return { items: merged, dupes };
}

export async function runBounded(items, concurrency, workerFn, shouldStop = () => false) {
  const limit = Math.max(1, Math.min(8, Math.floor(concurrency || 1)));
  const results = new Array(items.length);
  let nextIndex = 0;
  let stopped = false;
  async function worker() {
    while (!stopped) {
      const idx = nextIndex++;
      if (idx >= items.length) return;
      const res = await workerFn(items[idx], idx);
      results[idx] = res;
      if (shouldStop(res)) stopped = true;
    }
  }
  await Promise.all(Array.from({ length: Math.min(limit, items.length) }, worker));
  return { results, stopped };
}
export function sinceTimestamp(since = '', name = 'since') {
  if (since === '') return NaN;
  const date = new Date(since + 'T00:00:00Z');
  if (typeof since !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(since) ||
      !Number.isFinite(date.getTime()) || date.toISOString().slice(0, 10) !== since)
    throw Error('Invalid --' + name + ' (expected YYYY-MM-DD)');
  return date.getTime() / 1000;
}

// Explicit dates remain UTC by default. Resolve both local midnights independently
// so a daylight-saving transition can produce a 23- or 25-hour day.
let lastWindow;
export function discussionWindow({ since = '', until = '', timezone = 'UTC' } = {}) {
  if (lastWindow && lastWindow.since === since && lastWindow.until === until && lastWindow.timezone === timezone)
    return lastWindow.bounds;
  const first = sinceTimestamp(since);
  const after = sinceTimestamp(until, 'until') + 86400;
  if (after <= first) throw Error('Invalid --until: earlier than --since');
  let calendar;
  try {
    if (typeof timezone !== 'string' || !timezone) throw Error();
    calendar = new Intl.DateTimeFormat('sv-SE', { timeZone: timezone === 'local' ? undefined : timezone,
      year: 'numeric', month: '2-digit', day: '2-digit' });
  } catch { throw Error('Invalid --timezone (expected IANA zone or local)'); }
  const zone = calendar.resolvedOptions().timeZone;
  function midnight(seconds) {
    if (!Number.isFinite(seconds) || zone === 'UTC') return seconds;
    const date = new Date(seconds * 1000).toISOString().slice(0, 10);
    let lo = seconds - 86400, hi = seconds + 86400;
    while (lo < hi) {
      const mid = Math.floor((lo + hi) / 2);
      if (calendar.format(mid * 1000) < date) lo = mid + 1;
      else hi = mid;
    }
    return lo;
  }
  const bounds = Object.freeze({ start: midnight(first), end: midnight(after), timezone: zone });
  lastWindow = { since, until, timezone, bounds };
  return bounds;
}

export function utcTime(value) {
  if (typeof value === 'number') {
    if (!Number.isSafeInteger(value) || value <= 0 || value > 253402300799) return null;
    return new Date(value * 1000).toISOString();
  }
  if (typeof value !== 'string' || !/^\d{4}-\d\d-\d\d(?:T.*(?:Z|[+-]\d\d:\d\d))?$/.test(value)) return null;
  const stamp = Date.parse(value);
  const day = Date.parse(value.slice(0, 10));
  if (!Number.isFinite(stamp) || !Number.isFinite(day) ||
      new Date(day).toISOString().slice(0, 10) !== value.slice(0, 10)) return null;
  return new Date(stamp).toISOString();
}

export function inWindow(iso, options) {
  if (!options.since && !options.until) return true;
  if (!iso) return false;
  const { start, end } = discussionWindow(options);
  const seconds = Date.parse(iso) / 1000;
  return Number.isFinite(seconds) && (!Number.isFinite(start) || seconds >= start) &&
    (!Number.isFinite(end) || seconds < end);
}

export async function runQueries(queries, concurrency, search) {
  const { results, stopped } = await runBounded(queries, concurrency, async query => {
    try { return { value: await search(query) }; }
    catch (err) { return { query, error: err.message || String(err) }; }
  }, row => /HTTP (401|403|429)/.test(row.error));
  const batches = [];
  const queryErrors = [];
  const queryStats = [];
  queries.forEach((query, i) => {
    const row = results[i];
    if (row && 'value' in row) {
      const { hits, rawCount, unknownDates = 0 } = row.value;
      batches.push({ ...row.value, queryIndex: i + 1 });
      queryStats.push({ queryIndex: i + 1, raw: rawCount, kept: hits.length, unknownDates,
        status: hits.length ? 'ok' : rawCount ? 'filtered' : 'empty' });
    } else {
      const error = row?.error || 'skipped after access restriction';
      queryErrors.push({ query, error });
      const status = !row ? 'skipped' : /HTTP (401|403|429)/.test(error) ? 'restricted'
        : /timeout|timed out|abort/i.test(error) ? 'timeout' : 'failed';
      queryStats.push({ queryIndex: i + 1, status });
    }
  });
  if (!batches.length) throw Object.assign(Error(JSON.stringify(queryErrors)), { queryStats });
  const matches = new Map();
  for (const batch of batches) {
    for (const hit of batch.hits) {
      const key = String(hit.objectID ?? hit.id);
      if (!matches.has(key)) matches.set(key, new Set());
      matches.get(key).add(batch.queryIndex);
    }
  }
  for (const batch of batches) for (const hit of batch.hits)
    hit.queryIndices = [...matches.get(String(hit.objectID ?? hit.id))];
  return { batches, queryErrors, stopped, queryStats };
}

export function validateIndex(data, getId, totalKey) {
  if (!Array.isArray(data?.hits) || data.error || data.errors || data.success === false ||
      data.hits.some(hit => !/^\d+$/.test(String(getId(hit)))) ||
      (totalKey in data && (!Number.isSafeInteger(data[totalKey]) || data[totalKey] < data.hits.length)))
    throw Error('Invalid search index');
}

function validDetail(url, detail) {
  if (url.includes('/items/')) {
    return detail?.type === 'story' && String(detail.id) === url.split('/').at(-1) &&
      typeof detail.content === 'string' && Array.isArray(detail.rows) &&
      detail.rows.every(row => typeof row?.text === 'string' && Number.isInteger(row.depth));
  }
  if (url.includes('/replies/')) return Array.isArray(detail) &&
    detail.every(row => typeof row?.content === 'string' && Number.isInteger(row.floor));
  return typeof detail?.title === 'string' && typeof detail.content === 'string' &&
    String(detail.id) === new URL(url).searchParams.get('id');
}

const DISCUSSION_TTL_MS = 30 * 60 * 1000;
export function discussionCache(options) {
  const dir = options.cacheDir ?? defaultCacheDir();
  const ttl = Math.min(options.cacheTtlMs ?? DISCUSSION_TTL_MS, DISCUSSION_TTL_MS);
  let ready;
  return async (url, label, project) => {
    const publicDetail =
      /^https:\/\/(?:www\.v2ex\.com\/api\/(?:topics\/show\.json\?id=|replies\/show\.json\?topic_id=)|hn\.algolia\.com\/api\/v1\/items\/)\d+$/.test(
        url,
      );
    const enabled = publicDetail && options.useCache !== false && ttl > 0 && (ready ??= prepareCache(dir));
    const file = enabled && cachePathFor('discussion:v2:' + url, dir);
    const cached = file && !options.refresh && readCache(file, ttl);
    if (cached && cached.url === url && validDetail(url, cached.detail)) return cached.detail;
    const token = file && beginRequest(file);
    try {
      if (file && options.refresh) invalidateCache(file, token);
      const res = await safeFetch(url, requestOptions(options));
      if (!res.ok || res.partial) throw new Error(label + ' HTTP ' + res.status);
      let data;
      try {
        data = JSON.parse(res.body);
      } catch {
        throw Error(label + ' invalid JSON');
      }
      const detail = project(data);
      if (file && res.cacheable && res.url === url && detail != null) {
        writeCache(file, { url, detail }, Math.min(ttl, res.maxAgeMs), token);
      } else if (file && !res.cacheable && !options.refresh) {
        invalidateCache(file, token);
      }
      return detail;
    } finally { finishRequest(file, token); }
  };
}

export function preview(key, raw, size, options) {
  const value = String(raw ?? '');
  const limit = options.full || options.replyId ? value.length : size;
  return { [key]: value.slice(0, limit), originalChars: value.length, truncated: value.length > limit };
}

// Reserve one slot per signal, then sample the rest across the whole thread.
function mixedReplies(rows, budget, author, keyword, key) {
  if (!budget || rows.length <= budget) return rows;
  const term = keyword?.trim().toLowerCase();
  const picks = new Set([
    term && rows.find(r => r[key].toLowerCase().includes(term)),
    rows.find(r => /亲测|实测|我用|用了|我试|我买|我换|\bi (?:used|tried|tested)\b/i.test(r[key])),
    rows.findLast(r => author && (r.member ?? r.author) === author),
    rows.find(r => /失败|失效|回滚|退货|不推荐|\b(?:failed|broken|reverted|returned)\b/i.test(r[key])),
  ].filter(Boolean));
  const rest = rows.filter(r => !picks.has(r));
  const slots = budget - picks.size;
  for (let i = 0; i < slots; i++)
    picks.add(rest[Math.round(i * (rest.length - 1) / Math.max(1, slots - 1))]);
  return [...picks];
}

export function selectReplies(rows, reported, budget, author, options, key) {
  const filter = options.since || options.until;
  const eligible = filter ? rows.filter(row => inWindow(row.createdAt, options)) : rows;
  let chosen = eligible;
  const mode = options.mode || 'first';
  if (options.replyId) chosen = eligible.filter((r) => r.id != null && String(r.id) === String(options.replyId));
  else if (mode === 'mixed') chosen = mixedReplies(eligible, budget, author, options.keyword, key);
  else if (mode === 'author') chosen = eligible.filter((r) => author && (r.member ?? r.author) === author);
  else if (mode === 'keyword') {
    if (!options.keyword) throw Error('Expected --keyword');
    chosen = eligible.filter((r) => r[key].toLowerCase().includes(options.keyword.toLowerCase()));
  } else if (mode === 'last') chosen = budget ? eligible.slice(-budget) : [];
  else if (mode === 'spread' && eligible.length > budget && budget > 1) {
    chosen = Array.from(
      { length: budget },
      (_, i) => eligible[Math.round((i * (eligible.length - 1)) / (budget - 1))],
    );
  } else if (!['first', 'spread', 'all'].includes(mode)) throw Error('Unknown selection mode');
  const replyPreview = options.previewChars || (key === 'content' ? 240 : 260);
  const selected = chosen
    .slice(0, budget)
    .map((r) => ({ ...r, ...preview(key, r[key], replyPreview, options) }));
  const missing = options.replyId && !selected.length;
  return {
    selected,
    coverage: {
      status: missing || rows.length < reported ? 'partial' : 'retrieved',
      ...(missing ? { error: filter ? 'Reply ID not found in requested date window' : 'Reply ID not found in retrieved rows' } : {}),
      retrieved: rows.length,
      ...(filter ? {
        inWindow: eligible.length,
        unknownDates: rows.filter(row => !row.createdAt).length,
        outsideWindow: rows.filter(row => row.createdAt && !inWindow(row.createdAt, options)).length,
      } : {}),
      returned: selected.length,
      mode: options.replyId ? 'id' : mode,
      truncatedReplies: selected.filter((r) => r.truncated).length,
    },
  };
}
