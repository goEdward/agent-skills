import { discussionCache, preview, selectReplies, requestOptions } from '../lib/discussion.mjs';
import { safeFetch } from '../lib/http-client.mjs';
export async function searchV2ex(query, options = {}) {
  const {
    limit = 10,
    since = '',
    minReplies = 0,
    repliesPerTopic = 0,
    sort = 'sumup',

    sov2exBase = 'https://www.sov2ex.com',
    v2exBase = 'https://www.v2ex.com',
  } = options;

  const size = Math.min(50, Math.max(limit * 3, 20));
  const params = new URLSearchParams({ q: query, size: String(size), sort, order: '0' });
  if (since && /^\d{4}-\d{2}-\d{2}$/.test(since)) {
    const ts = Math.floor(Date.parse(`${since}T00:00:00Z`) / 1000);
    if (Number.isFinite(ts)) params.set('gte', String(ts));
  }
  const searchRes = await safeFetch(`${sov2exBase}/api/search?${params.toString()}`, {
    ...requestOptions(options),
  });
  if (!searchRes.ok) throw new Error(`sov2ex HTTP ${searchRes.status}`);
  const data = JSON.parse(searchRes.body);
  const seen = new Set();
  const topics = [];
  for (const hit of data.hits || []) {
    const s = hit._source || {};
    if (!s.id || seen.has(s.id)) continue;
    if (!/^\d+$/.test(String(s.id))) continue;
    if (!(options.verifyCounts && repliesPerTopic > 0) && (s.replies || 0) < minReplies) continue;
    seen.add(s.id);
    topics.push({
      id: s.id,
      title: s.title || '',
      created: (s.created || '').slice(0, 10),
      replies: s.replies || 0,
      member: s.member || '',
      url: `https://www.v2ex.com/t/${s.id}`,
      ...preview('content', s.content, 240, options),
      status: 'index_only',
      replyList: [],
    });
    if (topics.length >= limit) break;
  }

  if (repliesPerTopic > 0) {
    const readDetail = discussionCache(options);
    for (const topic of topics) {
      try {
        const detail = await fetchV2exTopic(topic.id, {
          ...options,
          readDetail,
          replies: repliesPerTopic,

          v2exBase,
        });
        Object.assign(topic, detail);
        if (/HTTP (401|403|429)/.test(detail.error)) break;
      } catch (err) {
        topic.error = err.message;
        topic.status = 'partial';
        if (/HTTP (401|403|429)/.test(err.message)) break;
      }
    }
  }
  return {
    total: data.total ?? topics.length,
    topics: topics.filter((t) => t.status === 'index_only' || t.error || t.replies >= minReplies),
  };
}

function parseTopicId(input) {
  const raw = String(input);
  if (/^\d+$/.test(raw)) return raw;
  const url = URL.parse(raw);
  const id = url?.pathname.match(/^\/t\/(\d+)\/?$/)?.[1];
  if (!id || !/^(?:[a-z0-9-]+\.)*v2ex\.com$/i.test(url.hostname) || !/^https?:$/.test(url.protocol))
    throw Error('Invalid V2EX topic ID or URL');
  return id;
}
export async function fetchV2exTopic(topicId, options = {}) {
  const { replies = 20, readDetail = discussionCache(options), v2exBase = 'https://www.v2ex.com' } = options;
  const id = parseTopicId(topicId);
  const topic = await readDetail(v2exBase + '/api/topics/show.json?id=' + id, 'V2EX topic', (data) => {
    const t = Array.isArray(data) ? data[0] : data;
    if (!t?.title || (t.id && String(t.id) !== id)) throw Error('Missing or mismatched V2EX topic');
    return {
      title: t.title,
      created: t.created,
      replies: t.replies,
      member: t.member?.username || '',
      content: String(t.content ?? ''),
    };
  });
  const item = {
    ...topic,
    id: Number(id),
    url: 'https://www.v2ex.com/t/' + id,
    created: topic.created ? new Date(topic.created * 1000).toISOString().slice(0, 10) : '',
    ...preview('content', topic.content, 300, options),
    replyList: [],
    retrieved: 0,
    returned: 0,
  };
  if (!replies) return { ...item, status: 'not_requested' };
  let rows;
  try {
    rows = await readDetail(v2exBase + '/api/replies/show.json?topic_id=' + id, 'V2EX replies', (data) => {
      if (!Array.isArray(data)) throw Error('Invalid V2EX replies');
      return data.map((r, i) => ({
        id: r.id,
        floor: i + 1,
        member: r.member?.username || '',
        content: String(r.content ?? ''),
      }));
    });
  } catch (err) {
    return { ...item, status: 'partial', error: err.message };
  }
  const { selected, coverage } = selectReplies(
    rows,
    topic.replies,
    replies,
    topic.member,
    options,
    'content',
  );
  return { ...item, ...coverage, replies: topic.replies ?? rows.length, replyList: selected };
}
