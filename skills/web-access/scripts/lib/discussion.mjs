import { defaultCacheDir, cachePathFor, prepareCache, readCache, writeCache, invalidateCache } from './cache.mjs';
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
    const cached = file && readCache(file, ttl, options.refresh);
    if (cached && cached.url === url && cached.detail != null) return cached.detail;
    const res = await safeFetch(url, requestOptions(options));
    if (!res.ok) throw new Error(label + ' HTTP ' + res.status);
    let data;
    try {
      data = JSON.parse(res.body);
    } catch {
      throw Error(label + ' invalid JSON');
    }
    const detail = project(data);
    if (file && res.cacheable && res.url === url && detail != null) {
      writeCache(file, { url, detail }, Math.min(ttl, res.maxAgeMs));
    } else if (file && !res.cacheable && !options.refresh) {
      invalidateCache(file);
    }
    return detail;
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
