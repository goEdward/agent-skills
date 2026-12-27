#!/usr/bin/env node
// 跨平台轻量静态网页抓取（带正文清洗、会话缓存、关键词过滤）及 V2EX / HN 公开 API 直取
// 依赖：Node.js 22+ 内置 HTML 解析器，无需另装依赖；自动阻断小红书与私有/内网地址。

import fs from 'node:fs';
import { timed } from './lib/timing.mjs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { classifyUrlForJina, redactUrl } from './url-safety.mjs';
import { validateFetchUrl } from './lib/site-policy.mjs';
export { validateFetchUrl, isBlockedXiaohongshuHost } from './lib/site-policy.mjs';
import { DEFAULT_TIMEOUT_MS, safeFetch } from './lib/http-client.mjs';
export { safeFetch };
import {
  defaultCacheDir,
  cachePathFor,
  prepareCache,
  readCache,
  writeCache,
  invalidateCache, beginRequest, finishRequest,
  DEFAULT_CACHE_TTL_MS,
} from './lib/cache.mjs';
const DEFAULT_MAX_CHARS = 8000;
import { extractDocument, pageIssue } from './lib/extract.mjs';
export { decodeHtmlEntities, extractCleanText, extractDocument } from './lib/extract.mjs';
import { selectPage } from './lib/select.mjs';
export { filterLinesWithContext } from './lib/select.mjs';
export async function fetchCleanPage(rawUrl, options = {}) {
  const {
    cacheDir = defaultCacheDir(),
    useCache = true,
    cacheTtlMs = DEFAULT_CACHE_TTL_MS,
    timeoutMs = DEFAULT_TIMEOUT_MS,
    allowPrivate = false,
  } = options;

  for (const key of ['whole','tables','outline','useCache','refresh','allowPrivate','fingerprint','cachePrepared']) {
    if (options[key] !== undefined && typeof options[key] !== 'boolean') throw Error('Invalid ' + key);
  }
  if (options.match != null && !(options.match instanceof RegExp) && (typeof options.match !== 'string' || !options.match.trim())) throw Error('Invalid match');
  if (options.section != null && !/^[1-9]\d*$/.test(String(options.section))) throw Error('Invalid section');
  const validated = validateFetchUrl(rawUrl, { allowPrivate }).href;
  const cacheFile = cachePathFor((options.whole ? 'whole:' : '') + validated, cacheDir);
  const cacheReady = useCache && (options.cachePrepared ?? prepareCache(cacheDir));
  const eligible = useCache && cacheReady && cacheTtlMs > 0 && classifyUrlForJina(validated).ok;
  let invalidation = null;
  let record = null;
  if (eligible && !options.refresh) {
    record = readCache(cacheFile, cacheTtlMs);
    if (!Array.isArray(record?.lines)) record = null;
    else record.issue ??= pageIssue(record.status, record);
  }
  const fromCache = Boolean(record);
  let cached = fromCache;

  if (!record) {
    const token = eligible && beginRequest(cacheFile);
    try {
      if (eligible && options.refresh) invalidation = invalidateCache(cacheFile, token);
      const res = await safeFetch(validated, {
        timeoutMs,
        allowPrivate,
        maxBytes: options.maxBytes,
        blockedHosts: options.blockedHosts,
        retries: options.retries,
      });
      const extracted = extractDocument(res.body, res.contentType || 'text/html', res.url, options);
      record = {
        url: res.url,
        status: res.status,
        contentType: res.contentType,
        ...extracted,
        issue: res.partial ? 'partial_response' : pageIssue(res.status, extracted),
        fetchedAt: new Date().toISOString(),
      };
      if (record.issue === 'possible_access_wall') options.blockedHosts?.add(new URL(res.url).hostname);
      if (eligible && !record.issue && res.ok && res.cacheable) {
        cached = writeCache(cacheFile, record, Math.min(cacheTtlMs, res.maxAgeMs), token);
      } else if (eligible && !res.cacheable && !invalidation) {
        invalidation = invalidateCache(cacheFile, token);
      }
    } finally { finishRequest(cacheFile, token); }
  }

  const result = selectPage(record, options);
  if (invalidation && !invalidation.ok && !cached) {
    result.warnings = [...result.warnings, 'cache_invalidation_failed'];
  }
  if (options.fingerprint && !record.issue) {
    const { fingerprint } = await import('./lib/dedupe.mjs');
    result.fingerprint = fingerprint(record.lines);
  }
  return { ...result, fromCache, cacheFile: cached ? cacheFile : null };
}

import { searchV2ex, fetchV2exTopic } from './adapters/v2ex.mjs';
import { searchHackerNews, fetchHnItem } from './adapters/hacker-news.mjs';
export { searchV2ex, fetchV2exTopic, searchHackerNews, fetchHnItem };

function reportQueryErrors(result) {
  if (result.queryErrors?.length) {
    process.stderr.write(JSON.stringify(result.queryErrors) + '\n');
    process.exitCode = 1;
  }
}

function parseCliArgs(argv) {
  const positional = [];
  const flags = {};
  const repeatable = new Set(['q']);
  const booleanFlags = new Set([
    'verify-counts',
    'whole',
    'tables',
    'outline',
    'full',
    'refresh',
    'no-cache',
    'allow-private',
    'json',
    'help',
  ]);
  const valued = new Set('q cache-dir mode keyword reply-id preview-chars max-bytes retries timeout limit since until timezone min-replies replies sort concurrency comments max-chars section offset match context base'.split(' '));
  const setFlag = (key, val) => {
    if (!booleanFlags.has(key) && !valued.has(key)) throw Error('Unknown --' + key);
    if (booleanFlags.has(key) ? val !== true : typeof val !== 'string' || !val.trim()) throw Error('Invalid --' + key);
    if (Object.hasOwn(flags, key) && !repeatable.has(key)) throw Error('Duplicate --' + key);
    if (repeatable.has(key)) {
      if (!Array.isArray(flags[key])) flags[key] = [];
      flags[key].push(val);
    } else {
      flags[key] = val;
    }
  };
  for (let i = 0; i < argv.length; i++) {
    const arg = argv[i];
    if (arg.startsWith('--')) {
      const eq = arg.indexOf('=');
      if (eq !== -1) {
        setFlag(arg.slice(2, eq), arg.slice(eq + 1));
      } else {
        const key = arg.slice(2);
        const next = argv[i + 1];
        if (next !== undefined && !next.startsWith('--') && !booleanFlags.has(key)) {
          setFlag(key, next);
          i++;
        } else {
          setFlag(key, true);
        }
      }
    } else {
      positional.push(arg);
    }
  }
  return { positional, flags };
}

function marker(r) {
  return r.truncated ? ' [truncated, original chars=' + r.originalChars + ']' : '';
}
function coverage(r) {
  const dates = r.inWindow == null ? '' : 'inWindow=' + r.inWindow + ' unknownDates=' + r.unknownDates + ' outsideWindow=' + r.outsideWindow;
  return [r.status, dates, 'retrieved=' + (r.retrieved ?? 0), 'returned=' + (r.returned ?? 0), r.error]
    .filter(Boolean)
    .join(' | ');
}
// Keep structural offsets so user-supplied line breaks cannot inflate coverage.
function appendReply(lines, line, row, spans) {
  if (Array.isArray(spans)) {
    const start = (spans.at(-1)?.end ?? lines.join('\n').length) + 1;
    const body = row.content ?? row.text ?? '';
    const bodyStart = start + line.length - marker(row).length - body.length;
    spans.push({ bodyStart: bodyStart + body.length - body.trimStart().length,
      bodyEnd: bodyStart + body.length, end: start + line.length, truncated: row.truncated });
  }
  lines.push(line);
}
export function formatV2exTopicText(t, spans) {
  const lines = [`=== [${t.createdAt || t.created || 'unknown'}] (${t.replies}r) ${t.title} ===`, `URL: ${t.url}`];
  if (t.content) lines.push(`OP(${t.member}): ${t.content}${marker(t)}`);
  for (const r of t.replyList || []) {
    appendReply(lines, `  #${r.floor} ${r.member} id=${r.id ?? '-'} ${r.createdAt || 'undated'}: ${r.content}${marker(r)}`, r, spans);
  }
  lines.push(coverage(t));
  return lines.join('\n');
}
export function formatHnItemText(it, spans) {
  const lines = [
    `=== [${it.createdAt || it.created || 'unknown'}] (${it.points}pt / ${it.numComments ?? '?'}c) ${it.title} ===`,
    `URL: ${it.url}${it.externalUrl ? ` | Link: ${redactUrl(it.externalUrl)}` : ''}`,
  ];
  if (it.content) lines.push('OP: ' + it.content + marker(it));
  lines.push(coverage(it));
  for (const c of it.comments || []) {
    appendReply(lines, `  - [${c.author}] id=${c.id ?? '-'} depth=${c.depth} ${c.createdAt || 'undated'}: ${c.text}${marker(c)}`, c, spans);
  }
  return lines.join('\n');
}
export function clipText(text, budget) {
  const cut = Math.max(0, budget);
  return text.slice(0, cut).replace(/[\uD800-\uDBFF]$/, '');
}

export function formatBudgetedBlocks(items, formatItem, summarizeOmitted, maxChars, onVisible) {
  const blocks = items.map(formatItem);
  const full = blocks.join('\n\n');
  if (!maxChars || maxChars <= 0 || full.length <= maxChars) {
    if (onVisible) blocks.forEach((block, i) => onVisible(i, block.length));
    return full;
  }
  let output = '';
  for (let i = 0; i < blocks.length; i++) {
    const block = (i ? '\n\n' : '') + blocks[i];
    const remaining = blocks.length - i - 1;
    const note = remaining ? '\n\n[omitted ' + remaining + ' item(s)]' : '';
    if (output.length + block.length + note.length <= maxChars) {
      onVisible?.(i, blocks[i].length);
      output += block;
      continue;
    }
    let omitted = i;
    if (!i) {
      const marker = '\n... [truncated by --max-chars]';
      const room = maxChars - note.length - marker.length;
      if (room < 1) return clipText('[omitted ' + items.length + ' item(s)]', maxChars);
      const shown = clipText(block, room);
      onVisible?.(i, shown.length);
      output = shown + marker;
      omitted++;
    }
    if (omitted < items.length) {
      output += '\n\n[omitted ' + (items.length - omitted) + ' item(s)]';
      for (const item of items.slice(omitted)) {
        const line = '\n' + summarizeOmitted(item);
        if (output.length + line.length > maxChars) break;
        output += line;
      }
    }
    break;
  }
  return output;
}

function collectQueries(positional, flags) {
  const list = [];
  const main = positional.slice(1).join(' ').trim();
  if (main) list.push(main);
  for (const q of flags.q || []) {
    if (typeof q === 'string' && q.trim()) list.push(q.trim());
  }
  return [...new Set(list)];
}

function printUsage() {
  process.stdout.write(
    [
      'Usage:',
      '  node fetch-clean.mjs <url> [--max-chars 8000] [--match REGEX] [--context 1] [--cache-dir DIR] [--no-cache]',
      '  node fetch-clean.mjs v2ex <query> [--q <query2> ...] [--limit 8] [--since YYYY-MM-DD] [--until YYYY-MM-DD] [--timezone local|Asia/Shanghai] [--min-replies 10] [--replies 15] [--concurrency 2] [--max-chars N] [--sort sumup|created]',
      '  node fetch-clean.mjs v2ex-topic <id> [--replies 20]',
      '  node fetch-clean.mjs hn <query> [--q <query2> ...] [--limit 5] [--since YYYY-MM-DD] [--until YYYY-MM-DD] [--timezone local|Asia/Shanghai] [--sort relevance|date] [--comments 6] [--concurrency 4] [--max-chars N]',
      '  node fetch-clean.mjs hn-item <id> [--comments 6]',
      '  node fetch-clean.mjs file <local.html> [--base URL] (offline)',
      '  Page: --outline | [--section N] [--tables] [--match REGEX] [--context 1] [--whole] [--offset N]',
      '  Discussion: --mode first|last|spread|author|keyword|mixed|all [--keyword TEXT] [--reply-id ID] [--preview-chars N] [--full]',
      '  Sampling respects --replies or --comments. V2EX search: --verify-counts with --replies N.',
      '  Network: --timeout 15000 --max-bytes 8388608 --retries 1 --cache-dir DIR [--no-cache | --refresh]',
      '  Output: --json. Cache limits: public pages 2 hours, public topic details 30 minutes.',
    ].join('\n') + '\n',
  );
}

async function main() {
  const { positional, flags } = parseCliArgs(process.argv.slice(2));
  if (!positional.length || flags.help) {
    printUsage();
    return;
  }

  const cacheOptions = {
    cacheDir: typeof flags['cache-dir'] === 'string' ? flags['cache-dir'] : defaultCacheDir(),
    refresh: Boolean(flags.refresh),
    verifyCounts: Boolean(flags['verify-counts']),
    mode: flags.mode,
    full: Boolean(flags.full),
    keyword: flags.keyword,
    since: flags.since,
    until: flags.until,
    timezone: flags.timezone,
    replyId: flags['reply-id'],
    previewChars: flags['preview-chars'] ? Number(flags['preview-chars']) : undefined,
    maxBytes: Number(flags['max-bytes'] || 8388608),
    retries: Number(flags.retries ?? 1),
    useCache: !flags['no-cache'],
  };
  const cmd = positional[0];
  const allowPrivate = Boolean(flags['allow-private']);
  const timeoutMs = flags.timeout ? Number(flags.timeout) : DEFAULT_TIMEOUT_MS;

  try {
    if (flags.refresh && flags['no-cache']) throw Error('Choose --refresh or --no-cache');
    if (flags.mode && !['first', 'last', 'spread', 'mixed', 'author', 'keyword', 'all'].includes(flags.mode))
      throw Error('Invalid --mode');
    if (flags.mode === 'keyword' && typeof flags.keyword !== 'string') throw Error('Expected --keyword TEXT');
    if (flags['reply-id'] && !/^\d+$/.test(flags['reply-id'])) throw Error('Expected --reply-id ID');
    if (flags.limit === '0') throw Error('Expected positive limit');
    for (const key of ['limit', 'comments', 'replies', 'min-replies', 'concurrency', 'max-chars', 'preview-chars']) {
      const cap = key === 'limit' ? 50 : key === 'concurrency' ? 8 : key === 'preview-chars' ? 4000 : 1000000;
      if (key in flags && (!/^\d+$/.test(flags[key]) || Number(flags[key]) > cap))
        throw Error('Invalid --' + key);
    }
    if ('preview-chars' in flags && Number(flags['preview-chars']) < 80) throw Error('Invalid --preview-chars');
    if ('concurrency' in flags && Number(flags.concurrency) < 1) throw Error('Invalid --concurrency');
    const discussionMaxChars = flags['max-chars'] ? Number(flags['max-chars']) : 0;
    if (cmd === 'v2ex') {
      const queries = collectQueries(positional, flags);
      if (!queries.length) throw new Error('Missing query for v2ex');
      const result = await searchV2ex(queries.length === 1 ? queries[0] : queries, {
        limit: flags.limit ? Number(flags.limit) : 8,
        minReplies: flags['min-replies'] ? Number(flags['min-replies']) : 0,
        repliesPerTopic: flags.replies ? Number(flags.replies) : 0,
        sort: typeof flags.sort === 'string' ? flags.sort : 'sumup',
        ...(flags.concurrency ? { concurrency: Number(flags.concurrency) } : {}),
        ...cacheOptions,
        timeoutMs,
        allowPrivate,
      });
      reportQueryErrors(result);
      if (flags.json) {
        process.stdout.write(JSON.stringify(result, null, 2) + '\n');
      } else {
        const label = queries.map((q) => `"${q}"`).join(' + ');
        const dedupedNote = result.deduped ? `, deduped=${result.deduped}` : '';
        process.stdout.write(`V2EX ${label} (hits=${result.topics.length}, total=${result.total}, checked=${result.checked}, rejectedDate=${result.rejectedDate}, rejectedReplies=${result.rejectedReplies}${dedupedNote})\n\n`);
        process.stdout.write(
          formatBudgetedBlocks(
            result.topics,
            formatV2exTopicText,
            (t) => `- [${t.id}] (${t.replies}r) ${t.title} | ${t.url}`,
            discussionMaxChars,
          ) + '\n',
        );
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

    if (cmd === 'hn' || cmd === 'hn-item') {
      const queries = cmd === 'hn-item' ? [positional.slice(1).join(' ').trim()].filter(Boolean) : collectQueries(positional, flags);
      if (!queries.length) throw new Error('Missing query for hn');
      const opts = {
        limit: flags.limit ? Number(flags.limit) : 5,
        sort: typeof flags.sort === 'string' ? flags.sort : 'relevance',
        comments: flags.comments ? Number(flags.comments) : 6,
        ...(flags.concurrency ? { concurrency: Number(flags.concurrency) } : {}),
        ...cacheOptions,
        timeoutMs,
        allowPrivate,
      };
      const items =
        cmd === 'hn-item'
          ? [await fetchHnItem(queries[0], opts)]
          : await searchHackerNews(queries.length === 1 ? queries[0] : queries, opts);
      reportQueryErrors(items);
      if (flags.json) {
        process.stdout.write(JSON.stringify(items, null, 2) + '\n');
      } else {
        process.stdout.write(
          formatBudgetedBlocks(
            items,
            formatHnItemText,
            (it) => `- [${it.id}] (${it.points}pt/${it.numComments ?? '?'}c) ${it.title} | ${it.url}`,
            discussionMaxChars,
          ) + '\n',
        );
      }
      return;
    }

    const selection = {
      whole: Boolean(flags.whole),
      tables: Boolean(flags.tables),
      outline: Boolean(flags.outline),
      section: flags.section,
      offset: Number(flags.offset || 0),
      maxChars: flags['max-chars'] ? Number(flags['max-chars']) : DEFAULT_MAX_CHARS,
      match: typeof flags.match === 'string' ? flags.match : null,
      context: flags.context ? Number(flags.context) : 1,
      ...cacheOptions,
      timeoutMs,
      allowPrivate,
    };
    let result;
    if (cmd === 'file') {
      const filename = positional[1];
      if (!filename || !fs.statSync(filename).isFile() || fs.statSync(filename).size > selection.maxBytes)
        throw Error('Expected a local HTML file within byte budget');
      const { decodeBytes } = await import('./lib/http-client.mjs');
      const doc = extractDocument(decodeBytes(fs.readFileSync(filename)), 'text/html', flags.base, selection);
      result = selectPage({ ...doc, url: '', status: 200, issue: pageIssue(200, doc) }, selection);
    } else result = await fetchCleanPage(cmd, selection);
    if (result.issue) process.exitCode = 1;
    if (flags.json) {
      process.stdout.write(JSON.stringify(result, null, 2) + '\n');
    } else {
      const meta = [
        `URL: ${result.url}`,
        `Status: ${result.status} | Cache: ${result.fromCache ? 'HIT' : 'MISS'} | Lines: ${result.matchedLines}/${result.totalLines}${result.truncated ? ' (truncated)' : ''}`,
      ];
      meta.push(
        'Sections: ' +
          result.sectionCount +
          ' | Tables: ' +
          result.tableCount +
          ' | Selected chars: ' +
          result.selectedChars,
      );
      if (result.nextOffset) meta.push('Continue: --offset ' + result.nextOffset);
      if (result.issue) meta.push('Issue: ' + result.issue);
      if (result.warnings.length) meta.push('Warnings: ' + result.warnings.join(', '));
      if (result.title) meta.push(`Title: ${result.title}`);
      process.stdout.write(meta.join('\n') + '\n---\n' + result.text + '\n');
    }
  } catch (err) {
    process.stderr.write(
      `fetch-clean error: ${err instanceof SyntaxError ? 'Invalid JSON or pattern' : err.message}\n`,
    );
    process.exitCode =
      err.code === 'SITE_POLICY' || err.code === 'XHS_BLOCKED' || err.code === 'X_BLOCKED' || err.code === 'PRIVATE_HOST_BLOCKED' ? 2 : 1;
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
  await timed('fetch-clean.total', main).catch(err => { console.error(err.message); process.exitCode = 1; });
}
