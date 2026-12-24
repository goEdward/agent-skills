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
export function sinceTimestamp(since = '') {
  if (since === '') return NaN;
  const date = new Date(since + 'T00:00:00Z');
  if (typeof since !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(since) ||
      !Number.isFinite(date.getTime()) || date.toISOString().slice(0, 10) !== since)
    throw Error('Invalid --since (expected YYYY-MM-DD)');
  return date.getTime() / 1000;
}

export async function runQueries(queries, concurrency, search) {
  const { results, stopped } = await runBounded(queries, concurrency, async query => {
    try { return { value: await search(query) }; }
    catch (err) { return { query, error: err.message || String(err) }; }
  }, row => /HTTP (401|403|429)/.test(row.error));
  const batches = [];
  const queryErrors = [];
  queries.forEach((query, i) => {
    const row = results[i];
    if (row && 'value' in row) batches.push(row.value);
    else queryErrors.push(row || { query, error: 'skipped after access restriction' });
  });
  if (!batches.length) throw Error(JSON.stringify(queryErrors));
  return { batches, queryErrors, stopped };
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
    const file = enabled && cachePathFor('discussion:' + url, dir);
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

export function selectReplies(rows, reported, budget, author, options, key) {
  let chosen = rows;
  const mode = options.mode || 'first';
  if (options.replyId) chosen = rows.filter((r) => r.id != null && String(r.id) === String(options.replyId));
  else if (mode === 'author') chosen = rows.filter((r) => author && (r.member ?? r.author) === author);
  else if (mode === 'keyword') {
    if (!options.keyword) throw Error('Expected --keyword');
    chosen = rows.filter((r) => r[key].toLowerCase().includes(options.keyword.toLowerCase()));
  } else if (mode === 'last') chosen = budget ? rows.slice(-budget) : [];
  else if (mode === 'spread' && rows.length > budget && budget > 1) {
    chosen = Array.from(
      { length: budget },
      (_, i) => rows[Math.round((i * (rows.length - 1)) / (budget - 1))],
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
      ...(missing ? { error: 'Reply ID not found in retrieved rows' } : {}),
      retrieved: rows.length,
      returned: selected.length,
      mode: options.replyId ? 'id' : mode,
      truncatedReplies: selected.filter((r) => r.truncated).length,
    },
  };
}
