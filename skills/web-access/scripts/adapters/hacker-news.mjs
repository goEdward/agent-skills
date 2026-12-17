import { safeFetch } from '../lib/http-client.mjs';
import { extractDocument } from '../lib/extract.mjs';
import { redactUrl } from '../url-safety.mjs';
import { discussionCache, requestOptions, selectReplies, preview } from '../lib/discussion.mjs';

function external(raw) {
  const url = URL.parse(raw);
  return url && /^https?:$/.test(url.protocol) ? redactUrl(url.href) : '';
}
function project(data) {
  if (!Array.isArray(data?.children)) throw Error('Invalid HN discussion');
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
    author: data.author,
    title: data.title,
    rows,
    content: extractDocument(data.text || '', 'text/html', 'https://news.ycombinator.com/').lines.join('\n'),
    externalUrl: external(data.url),
    points: data.points,
    created: data.created_at?.slice(0, 10),
  };
}
export async function fetchHnItem(id, options = {}, hit = {}) {
  if (!/^\d+$/.test(String(id))) throw Error('Invalid HN ID');
  const { comments = 6, hnBase = 'https://hn.algolia.com', readDetail = discussionCache(options) } = options;
  const item = {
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
  if (!comments) return { ...item, status: 'not_requested' };
  let detail;
  try {
    detail = await readDetail(hnBase + '/api/v1/items/' + id, 'HN item', project);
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
    ...preview('content', detail.content, 300, options),
    externalUrl: detail.externalUrl || item.externalUrl,
    points: detail.points ?? item.points,
    created: detail.created || item.created,
    author: detail.author || hit.author,
  };
}
export async function searchHackerNews(query, options = {}) {
  const { limit = 6, hnBase = 'https://hn.algolia.com' } = options;
  const params = new URLSearchParams({ query, hitsPerPage: String(limit), tags: 'story' });
  const res = await safeFetch(hnBase + '/api/v1/search?' + params, requestOptions(options));
  if (!res.ok) throw Error('HN Algolia HTTP ' + res.status);
  const data = JSON.parse(res.body);
  const items = [],
    readDetail = discussionCache(options);
  for (const hit of (data.hits || []).slice(0, limit)) {
    const item = await fetchHnItem(hit.objectID, { ...options, readDetail }, hit);
    items.push(item);
    if (/HTTP (401|403|429)/.test(item.error)) break;
  }
  return items;
}
