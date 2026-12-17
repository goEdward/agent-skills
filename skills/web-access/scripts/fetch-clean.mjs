#!/usr/bin/env node
// 跨平台轻量静态网页抓取（带正文清洗、会话缓存、关键词过滤）及 V2EX / HN 公开 API 直取
// 依赖：Node.js 22+ 标准库，零外部依赖；自动阻断小红书与私有/内网地址。

import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { classifyUrlForJina, redactUrl } from './url-safety.mjs';
import { validateFetchUrl } from './lib/site-policy.mjs';
export { validateFetchUrl, isBlockedXiaohongshuHost } from './lib/site-policy.mjs';
import { DEFAULT_TIMEOUT_MS, safeFetch } from './lib/http-client.mjs';
export { safeFetch };
import { defaultCacheDir, cachePathFor, prepareCache, readCache, writeCache, DEFAULT_CACHE_TTL_MS } from './lib/cache.mjs';
const DEFAULT_MAX_CHARS = 8000;
const NAMED_ENTITIES = {
  amp: '&',
  lt: '<',
  gt: '>',
  quot: '"',
  apos: "'",
  nbsp: ' ',
  ndash: '–',
  mdash: '—',
  hellip: '…',
  copy: '©',
  reg: '®',
  trade: '™',
  middot: '·',
  bull: '•',
  lsquo: '‘',
  rsquo: '’',
  ldquo: '“',
  rdquo: '”',
};

export function decodeHtmlEntities(text) {
  return String(text || '').replace(/&(#x[0-9a-f]+|#\d+|[a-z]+);/gi, (match, token) => {
    if (token[0] === '#') {
      const code =
        token[1] === 'x' || token[1] === 'X'
          ? parseInt(token.slice(2), 16)
          : parseInt(token.slice(1), 10);
      if (Number.isInteger(code) && code >= 0 && code <= 0x10ffff) {
        try {
          return String.fromCodePoint(code);
        } catch {
          return match;
        }
      }
      return match;
    }
    const lower = token.toLowerCase();
    return Object.prototype.hasOwnProperty.call(NAMED_ENTITIES, lower)
      ? NAMED_ENTITIES[lower]
      : match;
  });
}

export function extractCleanText(rawHtml, contentType = 'text/html') {
  const source = String(rawHtml || '');
  if (!/html|xml/i.test(contentType)) {
    const plainLines = source
      .replace(/\r\n?/g, '\n')
      .split('\n')
      .map((l) => l.trimEnd());
    return { title: '', lines: plainLines.filter((l, i, a) => l.trim() || (i > 0 && a[i - 1].trim())) };
  }

  const titleMatch = source.match(/<title[^>]*>([\s\S]*?)<\/title>/i);
  const title = titleMatch
    ? decodeHtmlEntities(titleMatch[1].replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim())
    : '';

  const stripped = source
    .replace(/<!--[\s\S]*?-->/g, ' ')
    .replace(/<(head|title|script|style|noscript|svg|template|iframe)\b[^>]*>[\s\S]*?<\/\1>/gi, '\n')
    .replace(/<\/?(?:p|div|section|article|main|aside|header|footer|nav|h[1-6]|li|tr|td|th|dt|dd|br|hr|blockquote|pre|figcaption)\b[^>]*>/gi, '\n')
    .replace(/<[^>]+>/g, ' ');

  const decoded = decodeHtmlEntities(stripped);
  const lines = [];
  let prev = '';
  for (const rawLine of decoded.split(/\r?\n/)) {
    const line = rawLine.replace(/\s+/g, ' ').trim();
    if (!line || line === prev) continue;
    lines.push(line);
    prev = line;
  }
  return { title, lines };
}

export function filterLinesWithContext(lines, pattern, context = 1) {
  const regex = pattern instanceof RegExp ? pattern : new RegExp(pattern, 'i');
  const keep = new Set();
  for (let i = 0; i < lines.length; i++) {
    if (regex.test(lines[i])) {
      for (let j = Math.max(0, i - context); j <= Math.min(lines.length - 1, i + context); j++) {
        keep.add(j);
      }
    }
  }
  const indices = [...keep].sort((a, b) => a - b);
  const out = [];
  let last = -2;
  for (const idx of indices) {
    if (last >= 0 && idx > last + 1) out.push('---');
    out.push(`[${idx + 1}] ${lines[idx]}`);
    last = idx;
  }
  return out;
}

export async function fetchCleanPage(rawUrl, options = {}) {
  const {
    maxChars = DEFAULT_MAX_CHARS,
    match = null,
    context = 1,
    cacheDir = defaultCacheDir(),
    useCache = true,
    cacheTtlMs = DEFAULT_CACHE_TTL_MS,
    timeoutMs = DEFAULT_TIMEOUT_MS,
    allowPrivate = false,
  } = options;

  const validated = validateFetchUrl(rawUrl, { allowPrivate }).href;
  const cacheFile = cachePathFor(validated, cacheDir);
  const eligible = useCache && prepareCache(cacheDir) && cacheTtlMs > 0 && classifyUrlForJina(validated).ok;
  let record = eligible ? readCache(cacheFile, cacheTtlMs, options.refresh) : null;
  const fromCache = Boolean(record);
  let cached = fromCache;

  if (!record) {
    const res = await safeFetch(validated, { timeoutMs, allowPrivate, maxBytes: options.maxBytes, retries: options.retries });
    const extracted = extractCleanText(res.body, res.contentType);
    record = {
      url: res.url,
      status: res.status,
      contentType: res.contentType,
      title: extracted.title,
      lines: extracted.lines,
      fetchedAt: new Date().toISOString(),
    };
    if (eligible && res.ok && res.cacheable) cached = writeCache(cacheFile, record, Math.min(cacheTtlMs, res.maxAgeMs));
  }

  const lines = match
    ? filterLinesWithContext(record.lines, match, context)
    : record.lines;
  const joined = lines.join('\n');
  const truncated = joined.length > maxChars;
  const text = truncated ? joined.slice(0, maxChars) : joined;

  return {
    url: redactUrl(record.url),
    status: record.status,
    title: record.title,
    fromCache,
    cacheFile: cached ? cacheFile : null,
    totalLines: record.lines.length,
    matchedLines: lines.length,
    truncated,
    text,
  };
}

function cleanSnippet(raw, maxLen = 240) {
  return decodeHtmlEntities(String(raw || '').replace(/<[^>]+>/g, ' '))
    .replace(/\s+/g, ' ')
    .trim()
    .slice(0, maxLen);
}

// Cache normalized public detail fields only. Search terms and result lists stay in memory.
const DISCUSSION_TTL_MS = 30 * 60 * 1000;
function discussionCache(options) {
  const dir = options.cacheDir ?? defaultCacheDir();
  const ttl = Math.min(options.cacheTtlMs ?? DISCUSSION_TTL_MS, DISCUSSION_TTL_MS);
  let ready;
  return async (url, label, project) => {
    const publicDetail = /^https:\/\/(?:www\.v2ex\.com\/api\/(?:topics\/show\.json\?id=|replies\/show\.json\?topic_id=)|hn\.algolia\.com\/api\/v1\/items\/)\d+$/.test(url);
    const enabled = publicDetail && options.useCache !== false && ttl > 0 && (ready ??= prepareCache(dir));
    const file = enabled && cachePathFor('discussion:' + url, dir);
    const cached = file && readCache(file, ttl, options.refresh);
    if (cached && cached.url === url && cached.detail != null) return cached.detail;
    const res = await safeFetch(url, { timeoutMs: options.timeoutMs, allowPrivate: options.allowPrivate });
    if (!res.ok) throw new Error(label + ' HTTP ' + res.status);
    const detail = project(JSON.parse(res.body));
    if (file && res.cacheable && res.url === url && detail != null) {
      writeCache(file, { url, detail }, Math.min(ttl, res.maxAgeMs));
    }
    return detail;
  };
}

export async function searchV2ex(query, options = {}) {
  const {
    limit = 10,
    since = '',
    minReplies = 0,
    repliesPerTopic = 0,
    sort = 'sumup',
    timeoutMs = DEFAULT_TIMEOUT_MS,
    allowPrivate = false,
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
    timeoutMs,
    allowPrivate,
  });
  if (!searchRes.ok) throw new Error(`sov2ex HTTP ${searchRes.status}`);
  const data = JSON.parse(searchRes.body);
  const seen = new Set();
  const topics = [];
  for (const hit of data.hits || []) {
    const s = hit._source || {};
    if (!s.id || seen.has(s.id)) continue;
    if ((s.replies || 0) < minReplies) continue;
    seen.add(s.id);
    topics.push({
      id: s.id,
      title: s.title || '',
      created: (s.created || '').slice(0, 10),
      replies: s.replies || 0,
      member: s.member || '',
      url: `https://www.v2ex.com/t/${s.id}`,
      content: cleanSnippet(s.content, 240),
      replyList: [],
    });
    if (topics.length >= limit) break;
  }

  if (repliesPerTopic > 0) {
    const readDetail = discussionCache(options);
    for (const topic of topics) {
      try {
        const detail = await fetchV2exTopic(topic.id, {
          readDetail,
          replies: repliesPerTopic,
          timeoutMs,
          allowPrivate,
          v2exBase,
        });
        topic.replies = detail.replies;
        topic.content = detail.content || topic.content;
        topic.replyList = detail.replyList;
      } catch (err) {
        topic.error = err.message;
      }
    }
  }
  return { total: data.total || topics.length, topics };
}

export async function fetchV2exTopic(topicId, options = {}) {
  const {
    replies = 20,
    readDetail = discussionCache(options),
    v2exBase = 'https://www.v2ex.com',
  } = options;

  const id = String(topicId).replace(/\D+/g, '');
  if (!id) throw new Error(`Invalid V2EX topic id: ${topicId}`);

  const [t, allReplies] = await Promise.all([
    readDetail(`${v2exBase}/api/topics/show.json?id=${id}`, 'V2EX topic', data => {
      const topic = Array.isArray(data) ? data[0] : data;
      if (!topic?.title) throw new Error('Missing V2EX topic');
      return { title: topic.title, created: topic.created, replies: topic.replies,
        member: topic.member?.username || '', content: cleanSnippet(topic.content, 300) };
    }),
    readDetail(`${v2exBase}/api/replies/show.json?topic_id=${id}`, 'V2EX replies', data => {
      if (!Array.isArray(data)) throw new Error('Invalid V2EX replies');
      return data.map((r, i) => ({
        floor: i + 1, member: r.member?.username || '', content: cleanSnippet(r.content, 240),
      }));
    }),
  ]);
  const replyList = allReplies.slice(0, replies);
  return {
    id: Number(id),
    title: t.title || '',
    created: t.created ? new Date(t.created * 1000).toISOString().slice(0, 10) : '',
    replies: t.replies ?? replyList.length,
    member: t.member,
    url: `https://www.v2ex.com/t/${id}`,
    content: t.content,
    replyList,
  };
}

export async function searchHackerNews(query, options = {}) {
  const {
    limit = 6,
    comments = 6,
    timeoutMs = DEFAULT_TIMEOUT_MS,
    allowPrivate = false,
    hnBase = 'https://hn.algolia.com',
  } = options;

  const params = new URLSearchParams({ query, hitsPerPage: String(limit) });
  const res = await safeFetch(`${hnBase}/api/v1/search?${params.toString()}`, {
    timeoutMs,
    allowPrivate,
  });
  if (!res.ok) throw new Error(`HN Algolia HTTP ${res.status}`);
  const data = JSON.parse(res.body);
  const items = [];
  const readDetail = discussionCache(options);
  for (const h of (data.hits || []).slice(0, limit)) {
    const oid = h.objectID;
    const item = {
      id: oid,
      title: h.title || h.story_title || '(untitled)',
      points: h.points ?? 0,
      numComments: h.num_comments ?? 0,
      created: (h.created_at || '').slice(0, 10),
      url: `https://news.ycombinator.com/item?id=${oid}`,
      externalUrl: h.url || '',
      comments: [],
    };
    if (comments > 0 && oid && item.numComments > 0) {
      try {
        const rows = await readDetail(`${hnBase}/api/v1/items/${oid}`, 'HN item', detail =>
          (detail.children || []).filter(c => c && c.text)
            .map(c => ({ author: c.author || '', text: cleanSnippet(c.text, 260) })));
        item.comments = rows.slice(0, comments);
      } catch {
        // 评论拉取失败保留主帖信息
      }
    }
    items.push(item);
  }
  return items;
}

function parseCliArgs(argv) {
  const positional = [];
  const flags = {};
  for (let i = 0; i < argv.length; i++) {
    const arg = argv[i];
    if (arg.startsWith('--')) {
      const eq = arg.indexOf('=');
      if (eq !== -1) {
        flags[arg.slice(2, eq)] = arg.slice(eq + 1);
      } else {
        const key = arg.slice(2);
        const next = argv[i + 1];
        if (next !== undefined && !next.startsWith('--') && !['refresh', 'no-cache', 'allow-private', 'json', 'help'].includes(key)) {
          flags[key] = next;
          i++;
        } else {
          flags[key] = true;
        }
      }
    } else {
      positional.push(arg);
    }
  }
  return { positional, flags };
}

function formatV2exTopicText(t) {
  const lines = [
    `=== [${t.created || 'unknown'}] (${t.replies}r) ${t.title} ===`,
    `URL: ${t.url}`,
  ];
  if (t.content) lines.push(`OP(${t.member}): ${t.content}`);
  for (const r of t.replyList || []) {
    lines.push(`  #${r.floor} ${r.member}: ${r.content}`);
  }
  if (t.error) lines.push(`  [replies error: ${t.error}]`);
  return lines.join('\n');
}

function printUsage() {
  process.stdout.write(
    [
      'Usage:',
      '  node fetch-clean.mjs <url> [--max-chars 8000] [--match REGEX] [--context 1] [--cache-dir DIR] [--no-cache]',
      '  node fetch-clean.mjs v2ex <query> [--limit 8] [--since YYYY-MM-DD] [--min-replies 10] [--replies 15] [--sort sumup|created]',
      '  node fetch-clean.mjs v2ex-topic <id> [--replies 20]',
      '  node fetch-clean.mjs hn <query> [--limit 5] [--comments 6]',
      '  All commands accept --cache-dir DIR and --no-cache. Cache limits: public pages 2 hours, public topic details 30 minutes.',
    ].join('\n') + '\n'
  );
}

async function main() {
  const { positional, flags } = parseCliArgs(process.argv.slice(2));
  if (!positional.length || flags.help) {
    printUsage();
    process.exit(0);
  }

  const cacheOptions = {
    cacheDir: typeof flags['cache-dir'] === 'string' ? flags['cache-dir'] : defaultCacheDir(),
    refresh: Boolean(flags.refresh),
    maxBytes: Number(flags['max-bytes'] || 8388608),
    retries: Number(flags.retries ?? 1),
    useCache: !flags['no-cache'],
  };
  const cmd = positional[0];
  const allowPrivate = Boolean(flags['allow-private']);
  const timeoutMs = flags.timeout ? Number(flags.timeout) : DEFAULT_TIMEOUT_MS;

  try {
    if (cmd === 'v2ex') {
      const query = positional.slice(1).join(' ').trim();
      if (!query) throw new Error('Missing query for v2ex');
      const result = await searchV2ex(query, {
        limit: flags.limit ? Number(flags.limit) : 8,
        since: typeof flags.since === 'string' ? flags.since : '',
        minReplies: flags['min-replies'] ? Number(flags['min-replies']) : 0,
        repliesPerTopic: flags.replies ? Number(flags.replies) : 0,
        sort: typeof flags.sort === 'string' ? flags.sort : 'sumup',
        ...cacheOptions,
        timeoutMs,
        allowPrivate,
      });
      if (flags.json) {
        process.stdout.write(JSON.stringify(result, null, 2) + '\n');
      } else {
        process.stdout.write(`V2EX "${query}" (hits=${result.topics.length}, total=${result.total})\n\n`);
        process.stdout.write(result.topics.map(formatV2exTopicText).join('\n\n') + '\n');
      }
      return;
    }

    if (cmd === 'v2ex-topic') {
      const id = positional[1];
      if (!id) throw new Error('Missing topic id for v2ex-topic');
      const topic = await fetchV2exTopic(id, {
        replies: flags.replies ? Number(flags.replies) : 20,
        ...cacheOptions,
        timeoutMs,
        allowPrivate,
      });
      if (flags.json) {
        process.stdout.write(JSON.stringify(topic, null, 2) + '\n');
      } else {
        process.stdout.write(formatV2exTopicText(topic) + '\n');
      }
      return;
    }

    if (cmd === 'hn') {
      const query = positional.slice(1).join(' ').trim();
      if (!query) throw new Error('Missing query for hn');
      const items = await searchHackerNews(query, {
        limit: flags.limit ? Number(flags.limit) : 5,
        comments: flags.comments ? Number(flags.comments) : 6,
        ...cacheOptions,
        timeoutMs,
        allowPrivate,
      });
      if (flags.json) {
        process.stdout.write(JSON.stringify(items, null, 2) + '\n');
      } else {
        for (const it of items) {
          process.stdout.write(`=== [${it.created}] (${it.points}pt / ${it.numComments}c) ${it.title} ===\n`);
          process.stdout.write(`URL: ${it.url}${it.externalUrl ? ` | Link: ${redactUrl(it.externalUrl)}` : ''}\n`);
          for (const c of it.comments) {
            process.stdout.write(`  - [${c.author}]: ${c.text}\n`);
          }
          process.stdout.write('\n');
        }
      }
      return;
    }

    const result = await fetchCleanPage(cmd, {
      maxChars: flags['max-chars'] ? Number(flags['max-chars']) : DEFAULT_MAX_CHARS,
      match: typeof flags.match === 'string' ? flags.match : null,
      context: flags.context ? Number(flags.context) : 1,
      ...cacheOptions,
      timeoutMs,
      allowPrivate,
    });
    if (flags.json) {
      process.stdout.write(JSON.stringify(result, null, 2) + '\n');
    } else {
      const meta = [
        `URL: ${result.url}`,
        `Status: ${result.status} | Cache: ${result.fromCache ? 'HIT' : 'MISS'} | Lines: ${result.matchedLines}/${result.totalLines}${result.truncated ? ' (truncated)' : ''}`,
      ];
      if (result.title) meta.push(`Title: ${result.title}`);
      process.stdout.write(meta.join('\n') + '\n---\n' + result.text + '\n');
    }
  } catch (err) {
    process.stderr.write(`fetch-clean error: ${err.message}\n`);
    process.exit(err.code === 'SITE_POLICY' || err.code === 'XHS_BLOCKED' || err.code === 'PRIVATE_HOST_BLOCKED' ? 2 : 1);
  }
}

function isDirectRun() {
  if (!process.argv[1]) return false;
  try {
    return fs.realpathSync(path.resolve(process.argv[1])) === fs.realpathSync(fileURLToPath(import.meta.url));
  } catch {
    return path.resolve(process.argv[1]) === fileURLToPath(import.meta.url);
  }
}

if (isDirectRun()) {
  await main();
}
