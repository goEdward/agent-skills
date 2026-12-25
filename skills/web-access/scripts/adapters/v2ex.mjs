import {
  discussionCache,
  interleaveUnique,
  normalizeQueries,
  preview,
  requestOptions,
  runBounded, runQueries, discussionWindow, utcTime, inWindow, validateIndex,
  selectReplies,
} from '../lib/discussion.mjs';
import { timed } from '../lib/timing.mjs';
import { safeFetch } from '../lib/http-client.mjs';

const RATE_LIMIT_RE = /HTTP (401|403|429)/;
const V2EX_PROMO_RE = /邀请码|接力|词元|redeem my code|10\s*亿|助力|成品号|代解封|卡网/i;
const GIVEAWAY_RE = /(?:回帖|回复|留言|留\s*(?:用户)?\s*ID|注册).{0,18}(?:赠送|送(?:额度|会员|积分|礼|券|\s*\d)|领取|领(?:福利|额度|会员|积分|券)|抽奖)|(?:免费|限时)试用.{0,12}(?:注册|回帖|领取)/i;
const V2EX_SUBSTANTIVE_RE = /用来|做什么|干嘛|体验|实测|评测|玩法|对比|踩坑|避坑|推荐|优缺点|怎么用|如何/;

function scoreV2exHit(title, content, tokens) {
  const t = String(title || '').toLowerCase();
  const c = String(content || '').toLowerCase();
  let score = 0;
  if (tokens.length) {
    let matched = 0;
    for (const tok of tokens) {
      if (t.includes(tok)) {
        score += 8;
        matched++;
      } else if (c.includes(tok)) {
        score += 4;
        matched++;
      }
    }
    if (matched === tokens.length) score += 20;
  }
  const isPromo =
    (V2EX_PROMO_RE.test(title) || (V2EX_PROMO_RE.test(content) && content.length < 240)) &&
    !V2EX_SUBSTANTIVE_RE.test(title);
  // Retain every candidate. Prefer first-hand reports over sign-up campaigns.
  const giveaway = GIVEAWAY_RE.test(title) || GIVEAWAY_RE.test(content.slice(0, 500));
  if ((isPromo || giveaway) && !tokens.some(tok => /赠送|邀请码|抽奖|注册|福利|试用|优惠/.test(tok))) score -= 40;
  else if (content.length >= 120) score += 6;
  return score;
}

// Some index versions send zone-less datetimes. Preserve the reported
// calendar date as a discovery hint, not a precise UTC instant.
function indexDay(raw) {
  if (typeof raw === 'string' && /^\d{4}-\d\d-\d\d[T ]\d\d:\d\d:\d\d(?:\.\d+)?$/.test(raw))
    return utcTime(raw.slice(0, 10))?.slice(0, 10);
  return utcTime(raw)?.slice(0, 10);
}

async function querySov2ex(query, options) {
  const { limit, minReplies, repliesPerTopic, sort, sov2exBase } = options;
  const size = Math.min(50, Math.max(limit * 3, 20));
  const params = new URLSearchParams({ q: query, size: String(size), sort, order: '0' });
  const { start: ts, end, timezone } = discussionWindow(options);
  const margin = timezone !== 'UTC' && repliesPerTopic > 0 ? 86400 : 0;
  if (Number.isFinite(ts)) params.set('gte', String(ts - margin));
  if (Number.isFinite(end)) params.set('lte', String(end + margin - 1));
  const searchRes = await safeFetch(`${sov2exBase}/api/search?${params.toString()}`, {
    ...requestOptions(options),
  });
  if (!searchRes.ok || searchRes.partial) throw new Error(`sov2ex HTTP ${searchRes.status}`);
  const data = JSON.parse(searchRes.body);
  validateIndex(data, hit => hit?._source?.id, 'total');
  const seen = new Set();
  const tokens = String(query || '').toLowerCase().split(/\s+/).filter(Boolean);
  const scored = [];
  for (const hit of data.hits || []) {
    const s = hit._source || {};
    if (!s.id || seen.has(s.id)) continue;
    if (!/^\d+$/.test(String(s.id))) continue;
    if (!(options.verifyCounts && repliesPerTopic > 0) && (s.replies || 0) < minReplies) continue;
    seen.add(s.id);
    const created = indexDay(s.created);
    const precise = typeof s.created === 'string' && s.created.length === 10 ? null : utcTime(s.created);
    if (precise) {
      if (!inWindow(precise, options)) continue;
    } else if (options.since || options.until) {
      if (!created) continue;
      const day = Date.parse(created) / 1000;
      if (margin) {
        if (day < ts - margin || day >= end + margin) continue;
      } else if ((options.since && created < options.since) || (options.until && created > options.until)) continue;
    }
    const rawTitle = s.title || '';
    const rawContent = String(s.content || '');
    scored.push({
      rank: scored.length,
      score: scoreV2exHit(rawTitle, rawContent, tokens),
      item: {
        id: s.id,
        title: rawTitle,
        created: created || '',
        createdAt: precise,
        replies: s.replies || 0,
        member: s.member || '',
        url: `https://www.v2ex.com/t/${s.id}`,
        ...preview('content', rawContent, options.previewChars || 240, options),
        status: 'index_only',
        replyList: [],
      },
    });
  }
  scored.sort((a, b) => b.score - a.score || a.rank - b.rank);
  const hits = scored.map((entry) => entry.item);
  return { total: data.total ?? hits.length, hits, rawCount: data.hits.length,
    unknownDates: data.hits.filter(h => !indexDay(h._source.created)).length };
}

export async function searchV2ex(query, options = {}) {
  const {
    limit = 10,
    since = '',
    minReplies = 0,
    repliesPerTopic = 0,
    sort = 'sumup',
    concurrency = 2,
    sov2exBase = 'https://www.sov2ex.com',
    v2exBase = 'https://www.v2ex.com',
  } = options;
  discussionWindow(options);
  const queries = normalizeQueries(query);
  if (!queries.length) throw new Error('Missing query for v2ex');
  const searchOpts = { ...options, limit, since, minReplies, repliesPerTopic, sort, sov2exBase };
  const { batches, queryErrors, stopped, queryStats } = await timed('v2ex.search', runQueries,
    queries,
    Math.min(3, concurrency),
    async (q) => querySov2ex(q, searchOpts),
  );
  const refill = repliesPerTopic > 0 && (minReplies > 0 || since || options.until);
  const budget = refill ? limit + Math.min(limit, 50) : limit;
  const { items: candidates, dupes } = interleaveUnique(
    batches.map((b) => b.hits),
    (t) => String(t.id),
    budget,
  );
  const total = batches.reduce((sum, b) => sum + (b?.total || 0), 0);

  const topics = [];
  let checked = 0, rejectedDate = 0, rejectedReplies = 0;
  if (stopped || !repliesPerTopic) topics.push(...candidates.slice(0, limit));
  else {
    const readDetail = discussionCache(options);
    await timed('v2ex.read', async () => {
      while (topics.length < limit && checked < candidates.length) {
        const wave = candidates.slice(checked, checked + limit - topics.length);
        const { stopped: restricted } = await runBounded(wave, Math.min(4, Math.max(1, concurrency)),
          async topic => {
            checked++;
            try {
              const detail = await fetchV2exTopic(topic.id, { ...options, readDetail, replies: repliesPerTopic, v2exBase });
              Object.assign(topic, detail, { created: detail.created || topic.created, createdAt: detail.createdAt || topic.createdAt });
            } catch (err) {
              topic.error = err.message;
              topic.status = 'partial';
            }
            return topic;
          }, res => Boolean(res?.error && RATE_LIMIT_RE.test(res.error)));
        for (const topic of wave) {
          if (topic.status === 'index_only') topics.push(topic);
          else if (!inWindow(topic.createdAt, options)) {
            rejectedDate++;
            if (topic.error) queryErrors.push({ topic: topic.id, error: topic.error });
          } else if (topic.error) topics.push(topic);
          else if (topic.replies < minReplies) rejectedReplies++;
          else topics.push(topic);
        }
        if (restricted) break;
      }
    });
  }
  return {
    total, queryStats, checked, rejectedDate, rejectedReplies,
    ...(queryErrors.length ? { queryErrors } : {}),
    ...(queries.length > 1 ? { queries, deduped: dupes } : {}),
    topics,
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
  discussionWindow(options);
  const id = parseTopicId(topicId);
  const topicPromise = readDetail(v2exBase + '/api/topics/show.json?id=' + id, 'V2EX topic', (data) => {
    const t = Array.isArray(data) ? data[0] : data;
    if (!t?.title || (t.id && String(t.id) !== id)) throw Error('Missing or mismatched V2EX topic');
    return {
      id: t.id,
      title: t.title,
      created: t.created,
      replies: t.replies,
      member: t.member?.username || '',
      content: String(t.content ?? ''),
    };
  });
  const repliesPromise = replies
    ? readDetail(v2exBase + '/api/replies/show.json?topic_id=' + id, 'V2EX replies', (data) => {
        if (!Array.isArray(data)) throw Error('Invalid V2EX replies');
        return data.map((r, i) => ({
          id: r.id,
          floor: i + 1,
          createdAt: utcTime(r.created),
          member: r.member?.username || '',
          content: String(r.content ?? ''),
        }));
      })
    : null;
  const [topicResult, repliesResult] = repliesPromise
    ? await Promise.allSettled([topicPromise, repliesPromise])
    : [await Promise.allSettled([topicPromise]).then((r) => r[0]), null];
  if (topicResult.status === 'rejected') {
    if (repliesResult?.status === 'rejected' && RATE_LIMIT_RE.test(repliesResult.reason.message))
      throw repliesResult.reason;
    throw topicResult.reason;
  }
  const topic = topicResult.value;
  const item = {
    ...topic,
    id: Number(id),
    url: 'https://www.v2ex.com/t/' + id,
    createdAt: utcTime(topic.created),
    created: utcTime(topic.created)?.slice(0, 10) || '',
    ...preview('content', topic.content, options.previewChars || 300, options),
    replyList: [],
    retrieved: 0,
    returned: 0,
  };
  if (!replies) return { ...item, status: 'not_requested' };
  if (repliesResult.status === 'rejected') {
    return { ...item, status: 'partial', error: repliesResult.reason.message };
  }
  const rows = repliesResult.value;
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
