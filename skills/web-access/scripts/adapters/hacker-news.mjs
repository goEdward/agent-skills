import { timed } from '../lib/timing.mjs';
import { safeFetch } from '../lib/http-client.mjs';
import { extractDocument } from '../lib/extract.mjs';
import { redactUrl } from '../url-safety.mjs';
import {
  discussionCache,
  interleaveUnique,
  normalizeQueries,
  preview,
  requestOptions,
  runBounded, runQueries, sinceTimestamp, validateIndex,
  selectReplies,
} from '../lib/discussion.mjs';

const RATE_LIMIT_RE = /HTTP (401|403|429)/;

function external(raw) {
  const url = URL.parse(raw);
  return url && /^https?:$/.test(url.protocol) ? redactUrl(url.href) : '';
}
function project(data, id) {
  if (!Array.isArray(data?.children) || String(data.id) !== String(id) || data.type !== 'story') throw Error('Invalid HN discussion');
  const rows = [];
  const stack = data.children
    .slice()
    .reverse()
    .map((c) => [c, 0, data.id]);
  while (stack.length) {
    const [c, depth, parentId] = stack.pop();
    if (!c) continue;
    if (c.text)
      rows.push({
        id: c.id,
        parentId,
        depth,
        author: c.author || '',
        text: extractDocument(c.text, 'text/html', 'https://news.ycombinator.com/').lines.join('\n'),
      });
    for (let i = (c.children?.length || 0) - 1; i >= 0; i--) stack.push([c.children[i], depth + 1, c.id]);
  }
  return {
    id: data.id, type: data.type,
    author: data.author,
    title: data.title,
    rows,
    content: extractDocument(data.text || '', 'text/html', 'https://news.ycombinator.com/').lines.join('\n'),
    externalUrl: external(data.url),
    points: data.points,
    created: data.created_at?.slice(0, 10),
  };
}
function baseHnItem(id, hit = {}) {
  return {
    id,
    title: hit.title || hit.story_title || '(untitled)',
    points: hit.points ?? 0,
    numComments: hit.num_comments ?? null,
    created: (hit.created_at || '').slice(0, 10),
    url: 'https://news.ycombinator.com/item?id=' + id,
    externalUrl: external(hit.url),
    comments: [],
    retrieved: 0,
    returned: 0,
  };
}
export async function fetchHnItem(id, options = {}, hit = {}) {
  if (!/^\d+$/.test(String(id))) throw Error('Invalid HN ID');
  const { comments = 6, hnBase = 'https://hn.algolia.com', readDetail = discussionCache(options) } = options;
  const item = baseHnItem(id, hit);
  if (!comments) return { ...item, status: 'not_requested' };
  let detail;
  try {
    detail = await readDetail(hnBase + '/api/v1/items/' + id, 'HN item', data => project(data, id));
  } catch (err) {
    return { ...item, status: 'partial', error: err.message };
  }
  const { selected, coverage } = selectReplies(
    detail.rows,
    item.numComments,
    comments,
    detail.author || hit.author,
    options,
    'text',
  );
  return {
    ...item,
    title: detail.title || item.title,
    ...coverage,
    comments: selected,
    ...preview('content', detail.content, options.previewChars || 300, options),
    externalUrl: detail.externalUrl || item.externalUrl,
    points: detail.points ?? item.points,
    created: detail.created || item.created,
    author: detail.author || hit.author,
  };
}
export async function searchHackerNews(query, options = {}) {
  const {
    limit = 6,
    since = '',
    sort = 'relevance',
    concurrency = 4,
    hnBase = 'https://hn.algolia.com',
  } = options;
  const queries = normalizeQueries(query);
  if (!queries.length) throw Error('Missing query for hn');
  const endpoint = sort === 'date' ? '/api/v1/search_by_date?' : '/api/v1/search?';
  const sinceTs = sinceTimestamp(since);
  const { batches, queryErrors, stopped } = await timed('hn.search', runQueries, queries, Math.min(4, concurrency), async (q) => {
    const params = new URLSearchParams({ query: q, hitsPerPage: String(limit), tags: 'story' });
    if (Number.isFinite(sinceTs)) params.set('numericFilters', `created_at_i>=${sinceTs}`);
    const res = await safeFetch(hnBase + endpoint + params, requestOptions(options));
    if (!res.ok || res.partial) throw Error('HN Algolia HTTP ' + res.status);
    const data = JSON.parse(res.body);
    validateIndex(data, hit => hit?.objectID, 'nbHits');
    return data.hits;
  });
  const { items: hits } = interleaveUnique(batches, (h) => h?.objectID, limit);
  const readDetail = discussionCache(options);
  const { results } = await timed('hn.read', runBounded,
    stopped ? [] : hits,
    Math.min(6, Math.max(1, concurrency)),
    async (hit) => fetchHnItem(hit.objectID, { ...options, readDetail }, hit),
    (item) => Boolean(item?.error && RATE_LIMIT_RE.test(item.error)),
  );
  const items = hits.map((hit, idx) => results[idx] || { ...baseHnItem(hit.objectID, hit), status: 'index_only' });
  if (queryErrors.length) items.queryErrors = queryErrors;
  return items;
}
