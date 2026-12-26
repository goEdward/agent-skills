#!/usr/bin/env node
// Cross-source concurrent public fetcher: fans out V2EX, HN, and static URLs in parallel
// with per-source rate limiting, deduplication, and unified character budgeting.

import fs from 'node:fs';
import { timed } from './lib/timing.mjs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { parseArgs } from 'node:util';
import {
  clipText,
  formatBudgetedBlocks,
  formatHnItemText,
  formatV2exTopicText,
  searchHackerNews,
  searchV2ex,
} from './fetch-clean.mjs';
import { collectPages } from './collect-pages.mjs';
import { runSurvey } from './seller-survey.mjs';
import { isDirectRun } from './user-data.mjs';
import { discussionWindow, normalizeQueries } from './lib/discussion.mjs';
import { checkSellerPolicy, parseSearchResultHtml, parseQuestionStaticHtml } from './wearesellers-scan.mjs';

function checkWearesellersBrowserOnly(policyPath) {
  const relative = '../references/site-patterns/wearesellers.com.md';
  const candidates = [
    ...(policyPath ? [policyPath] : []),
    path.resolve(path.dirname(fileURLToPath(import.meta.url)), relative),
    ...(isDirectRun(import.meta.url) ? [path.resolve(path.dirname(process.argv[1]), relative)] : []),
  ];
  for (const policy of new Set(candidates)) {
    let text;
    try {
      text = fs.readFileSync(policy, 'utf8');
    } catch (err) {
      throw new Error(`Unable to read wearesellers site policy (${policy}): ${err.code || err.message}`);
    }
    checkSellerPolicy(text);
  }
}

export async function runResearchBatch(spec, options = {}) {
  const window = discussionWindow(options);
  const v2exQueries = normalizeQueries(spec.v2ex || []);
  const hnQueries = normalizeQueries(spec.hn || []);
  const wearesellersQueries = (spec.wearesellers || []).map((q) => String(q).trim()).filter(Boolean);
  const urls = (spec.urls || []).map((u) => String(u).trim()).filter(Boolean);
  if (!v2exQueries.length && !hnQueries.length && !wearesellersQueries.length && !urls.length) {
    throw new Error('Expected at least one --v2ex, --hn, --wearesellers, or --url target');
  }

  // Validate shared options before any channel starts network work.
  if (v2exQueries.length || hnQueries.length) {
    if (!['first', 'last', 'spread', 'mixed', 'author', 'keyword', 'all'].includes(options.mode ?? 'spread'))
      throw Error('Invalid --mode');
    if (options.mode === 'keyword' && (typeof options.keyword !== 'string' || !options.keyword.trim()))
      throw Error('Expected --keyword TEXT');
  }
  let match = options.match ?? null;
  if (urls.length) {
    if (options.outline && (options.tables || options.match)) throw Error('Use --outline separately');
    if (options.match != null && !(options.match instanceof RegExp)) {
      if (typeof options.match !== 'string' || !options.match.trim()) throw Error('Invalid --match');
      try { match = new RegExp(options.match, 'i'); } catch { throw Error('Invalid --match regex'); }
    }
    if (options.context != null && (!Number.isSafeInteger(options.context) || options.context < 0))
      throw Error('Invalid --context');
  }
  const rawConcurrency = options.concurrency === undefined ? 4 : Number(options.concurrency);
  const concurrency = Math.max(1, Math.min(8, Number.isFinite(rawConcurrency) && rawConcurrency > 0 ? rawConcurrency : 4));
  const tasks = [];
  const keys = [];

  if (v2exQueries.length) {
    keys.push('v2ex');
    tasks.push(
      searchV2ex(v2exQueries, {
        limit: options.limit ?? 6,
        since: options.since ?? '',
        until: options.until ?? '',
        timezone: window.timezone,
        sort: options.sort === 'date' ? 'created' : options.sort || 'sumup',
        minReplies: options.minReplies ?? 0,
        repliesPerTopic: options.replies ?? 10,
        verifyCounts: Boolean(options.verifyCounts),
        mode: options.mode || 'spread',
        keyword: options.keyword,
        previewChars: options.previewChars,
        concurrency: Math.min(3, concurrency),
        useCache: options.useCache !== false,
        refresh: Boolean(options.refresh),
        cacheDir: options.cacheDir,
        timeoutMs: options.timeoutMs,
        allowPrivate: Boolean(options.allowPrivate),
        sov2exBase: options.sov2exBase,
        v2exBase: options.v2exBase,
      }),
    );
  }
  if (hnQueries.length) {
    keys.push('hn');
    tasks.push(
      searchHackerNews(hnQueries, {
        limit: options.limit ?? 5,
        since: options.since ?? '',
        until: options.until ?? '',
        timezone: window.timezone,
        sort: options.sort === 'created' ? 'date' : options.sort === 'date' ? 'date' : 'relevance',
        comments: options.comments ?? 6,
        mode: options.mode || 'spread',
        keyword: options.keyword,
        previewChars: options.previewChars,
        concurrency: Math.min(4, concurrency),
        useCache: options.useCache !== false,
        refresh: Boolean(options.refresh),
        cacheDir: options.cacheDir,
        timeoutMs: options.timeoutMs,
        allowPrivate: Boolean(options.allowPrivate),
        hnBase: options.hnBase,
      }),
    );
  }
  if (wearesellersQueries.length) {
    keys.push('wearesellers');
    tasks.push(
      (async () => {
        checkWearesellersBrowserOnly(options.wearesellersPolicyPath);
        const raw = await runSurvey(
          'survey',
          {
            queries: wearesellersQueries.join(','),
            ...(options.since ? { since: options.since } : {}),
            mode: options.wearesellersMode || 'quick',
            ...(options.wearesellersMust ? { must: options.wearesellersMust } : {}),
            ...(options.wearesellersTerms ? { terms: options.wearesellersTerms } : {}),
            ...(options.useCache === false ? { 'no-cache': true } : {}),
            ...(options.refresh ? { refresh: true } : {}),
            ...(options.cacheDir ? { 'cache-dir': options.cacheDir } : {}),
          },
          [parseSearchResultHtml, parseQuestionStaticHtml], fetch,
        );
        return JSON.parse(raw);
      })(),
    );
  }
  if (urls.length) {
    keys.push('pages');
    tasks.push(
      collectPages(urls, {
        concurrency,
        dedupe: options.dedupe !== false,
        useCache: options.useCache !== false,
        refresh: Boolean(options.refresh),
        maxChars: options.pageMaxChars ?? 3000,
        cacheDir: options.cacheDir,
        outline: Boolean(options.outline),
        tables: Boolean(options.tables),
        match,
        context: options.context ?? 1,
        timeoutMs: options.timeoutMs,
      }),
    );
  }

  const settled = await Promise.allSettled(tasks);
  const out = { errors: {} };
  const queryStats = {};
  for (let i = 0; i < keys.length; i++) {
    const key = keys[i];
    if (settled[i].status === 'fulfilled') {
      const data = settled[i].value;
      out[key] = data;
      if (data.queryStats) queryStats[key] = data.queryStats;
      if (data.queryErrors?.length) out.errors[key] = JSON.stringify(data.queryErrors);
      if (key === 'wearesellers' && (data.failed || data.stopped || data.unreadBodies || data.skippedUnknown)) {
        out.errors[key] = `stopped=${data.stopped || '-'} failed=${data.failed} unreadBodies=${data.unreadBodies} unknownDate=${data.skippedUnknown || 0}`;
      }
    } else {
      if (settled[i].reason?.queryStats) queryStats[key] = settled[i].reason.queryStats;
      out.errors[key] = settled[i].reason?.message || String(settled[i].reason);
    }
  }

  const details = [...(out.v2ex?.topics || []), ...(out.hn || [])];
  const coverage = {
    ...(options.since ? { since: Object.fromEntries(keys.filter(key => key !== 'pages').map(key => [key, options.since])) } : {}),
    ...(options.until ? { until: Object.fromEntries(keys.filter(key => key === 'hn' || key === 'v2ex').map(key => [key, options.until])) } : {}),
    ...(options.since || options.until ? {
      timezone: window.timezone,
      repliesUnknownDate: details.reduce((sum, row) => sum + (row.unknownDates || 0), 0),
      repliesOutsideWindow: details.reduce((sum, row) => sum + (row.outsideWindow || 0), 0),
    } : {}),
    partialItems: details.filter(item => item.status === "partial").length,
    detailErrors: details.filter(item => item.error).length,
    ...Object.fromEntries(Object.entries(queryStats).map(([source, stats]) =>
      [source + 'Attempted', stats.filter(stat => stat.status !== 'skipped').length])),
    v2exQueries: v2exQueries.length,
    v2exTopics: out.v2ex?.topics?.length ?? 0,
    ...(out.v2ex ? { v2exChecked: out.v2ex.checked, v2exRejectedDate: out.v2ex.rejectedDate,
      v2exRejectedReplies: out.v2ex.rejectedReplies } : {}),
    v2exRepliesRetrieved: (out.v2ex?.topics || []).reduce((s, t) => s + (t.retrieved || 0), 0),
    v2exRepliesReturned: (out.v2ex?.topics || []).reduce((s, t) => s + (t.returned || 0), 0),
    v2exDeduped: out.v2ex?.deduped ?? 0,
    hnQueries: hnQueries.length,
    hnItems: out.hn?.length ?? 0,
    hnCommentsRetrieved: (out.hn || []).reduce((s, it) => s + (it.retrieved || 0), 0),
    hnCommentsReturned: (out.hn || []).reduce((s, it) => s + (it.returned || 0), 0),
    wearesellersQueries: wearesellersQueries.length,
    wearesellersIndexed: out.wearesellers?.indexed ?? 0,
    wearesellersScreened: out.wearesellers?.screened ?? 0,
    wearesellersItems: out.wearesellers?.items?.length ?? 0,
    pageInputs: urls.length,
    pagesReturned: out.pages?.coverage?.returned ?? 0,
    pagesFailedOrSkipped: out.pages?.coverage?.failedOrSkipped ?? 0,
    channelErrors: Object.keys(out.errors).length,
  };
  return { ...out, queryStats, coverage };
}

function formatPageBlock(page, spans) {
  const head = `=== [PAGE ${page.status ?? 'ERR'} #${page.id}] ${page.title || page.source || ''} ===\nURL: ${page.url || page.source || ''}`;
  if (page.sameUrlAs) return `${head}\n[sameUrlAs #${page.sameUrlAs}]`;
  if (page.sameContentAs) return `${head}\n[sameContentAs #${page.sameContentAs}]`;
  if (page.error) return `${head}\nError: ${page.error}`;
  if (page.warnings?.includes('no_match')) return head + '\n[no_match: check outline or relax --match]';
  const note = page.similarTo ? ` | similarTo=#${page.similarTo}` : '';
  const body = page.text || '';
  const prefix = `${head}\nCache: ${page.fromCache ? 'HIT' : 'MISS'} | Fetched: ${body.length}/${page.selectedChars ?? body.length}${page.truncated ? ' [truncated]' : ''}${note}\n`;
  if (body.trim()) spans.push({ offsetBase: prefix.length, bodyStart: prefix.length + body.length - body.trimStart().length,
    bodyEnd: prefix.length + body.length, truncated: page.truncated });
  return prefix + body;
}

// Give each page a readable excerpt only when its heading and body can fit.
// Otherwise retain the ordered fallback and its omission count.
function pageExcerpts(blocks, spans, limit, onVisible) {
  if (blocks.length < 2) return;
  const room = limit - 2 * (blocks.length - 1);
  const needs = blocks.map(block => block.length);
  if (needs.reduce((sum, n) => sum + n, 0) <= room) return;
  const marker = '\n… [truncated]';
  const partial = needs.map((n, i) => spans[i][0]?.truncated ? n : 0);
  const available = room - needs.reduce((sum, n, i) => sum + n - partial[i], 0);
  if (available <= 0) return;
  const shares = allocateBudgets(partial, available);
  if (partial.some((n, i) => n > shares[i] && shares[i] < spans[i][0].bodyStart + 120 + marker.length)) return;
  return blocks.map((block, i) => {
    const cut = shares[i] < partial[i];
    const text = cut ? clipText(block, shares[i] - marker.length) : block;
    onVisible(i, text.length);
    return cut ? text + marker : text;
  }).join('\n\n');
}

function formatWearesellersBlock(item) {
  const url = `https://www.wearesellers.com/question/${item.id}`;
  const head = `=== [${item.date || 'unknown'}] (${item.replies ?? 0}r | score=${item.score}${item.dissent ? ' | dissent' : ''}) ${item.title} ===\nURL: ${url}`;
  return item.excerpt ? `${head}\nOP: ${item.excerpt}` : head;
}

export function allocateBudgets(needs, totalBudget) {
  const keys = Object.keys(needs);
  if (!keys.length) return {};
  const alloc = {};
  let remaining = Math.max(0, Math.floor(totalBudget));
  let pending = [...keys];
  while (pending.length) {
    const share = Math.floor(remaining / pending.length);
    const small = pending.filter((k) => needs[k] <= share);
    if (!small.length) {
      let extra = remaining - share * pending.length;
      for (const k of pending) {
        alloc[k] = share + (extra > 0 ? 1 : 0);
        if (extra > 0) extra--;
      }
      break;
    }
    for (const k of small) {
      alloc[k] = needs[k];
      remaining = Math.max(0, remaining - needs[k]);
    }
    pending = pending.filter((k) => needs[k] > share);
  }
  return alloc;
}

export function formatResearchBatchText(result, maxChars = 8000) {
  const channels = [];
  if (result.v2ex) {
    channels.push({
      key: 'v2ex',
      header: `## V2EX (topics=${result.v2ex.topics.length}, deduped=${result.v2ex.deduped ?? 0})`,
      items: result.v2ex.topics,
      format: formatV2exTopicText,
      summarize: (t) => `- [${t.id}] (${t.replies}r) ${t.title} | ${t.url}`,
    });
  }
  if (result.hn) {
    channels.push({
      key: 'hn',
      header: `## Hacker News (items=${result.hn.length})`,
      items: result.hn,
      format: formatHnItemText,
      summarize: (it) => `- [${it.id}] (${it.points}pt/${it.numComments ?? '?'}c) ${it.title} | ${it.url}`,
    });
  }
  if (result.wearesellers) {
    channels.push({
      key: 'wearesellers',
      header: `## WeAreSellers (${result.wearesellers.coverage || 'items=' + (result.wearesellers.items?.length ?? 0)})`,
      items: result.wearesellers.items || [],
      format: formatWearesellersBlock,
      summarize: (it) => `- [${it.id}] (${it.replies ?? 0}r) ${it.title} | https://www.wearesellers.com/question/${it.id}`,
    });
  }
  if (result.pages) {
    channels.push({
      key: 'pages',
      header: `## Pages (returned=${result.pages.coverage.returned}/${result.pages.coverage.inputs})`,
      items: result.pages.pages,
      format: formatPageBlock,
      summarize: (p) => `- [#${p.id}] ${p.title || p.source} | ${p.url || p.source}`,
    });
  }

  const visible = {};
  let displayedPages;
  let resumeOffsets;
  const needs = {};
  const formattedByChannel = new Map();
  for (const ch of channels) {
    const forum = ch.key === 'v2ex' || ch.key === 'hn';
    const spans = ch.items.map(() => []);
    const blocks = ch.items.map((item, i) => ch.format(item, spans[i]));
    if (forum || ch.key === 'pages') {
      const max = spans.reduce((count, rows) => count + rows.length, 0);
      const counts = { full: max, fragments: max };
      if (forum) visible[ch.key] = counts;
      else {
        displayedPages = counts;
        ch.spans = spans;
        // Reserve space for offsets before the final output budget is applied.
        resumeOffsets = Object.fromEntries(ch.items.filter(p => p.text).map(p => [p.id, p.text.length]));
      }
      ch.onVisible = (index, chars) => {
        for (const row of spans[index]) {
          if (chars <= row.bodyStart || row.bodyEnd <= row.bodyStart) continue;
          if (row.truncated || chars < row.bodyEnd) {
            counts.fragments++;
            if (!forum) resumeOffsets[ch.items[index].id] = chars - row.offsetBase;
          } else counts.full++;
        }
      };
    }
    formattedByChannel.set(ch.key, blocks);
    const rawLen = blocks.join('\n\n').length;
    needs[ch.key] = Math.max(120, rawLen);
  }
  const labels = { v2ex: 'V2EX', hn: 'Hacker News', wearesellers: 'WeAreSellers', pages: 'Pages' };
  for (const [key, error] of Object.entries(result.errors || {})) {
    const errorKey = key + 'Error';
    channels.push({ key: errorKey, header: '## ' + labels[key] + ' Error', error: String(error) });
    needs[errorKey] = String(error).length;
  }
  // Reserve the widest possible counters before allocating the text budget.
  // Keep the JSON contract intact. Omit only counters for unused channels in text.
  const coverage = { ...result.coverage };
  for (const key of Object.keys(coverage)) {
    const source = key.match(/^(wearesellers|v2ex|hn|page)/)?.[0];
    if (source && coverage[key] === 0 && result.coverage[source === 'page' ? 'pageInputs' : source + 'Queries'] === 0)
      delete coverage[key];
  }
  const renderFooter = () => '## Coverage\n' + JSON.stringify({
    ...coverage, ...(result.queryStats && Object.keys(result.queryStats).length ? { queries: result.queryStats } : {}),
    ...(displayedPages && { displayedPages }),
    ...(resumeOffsets && Object.keys(resumeOffsets).length && { resumeOffsets }),
    ...(Object.keys(visible).length ? { displayedReplies: visible } : {}),
  }) + '\n';
  const footer = renderFooter();
  if (displayedPages) {
    displayedPages.full = displayedPages.fragments = 0;
    resumeOffsets = {};
  }
  for (const counts of Object.values(visible)) counts.full = counts.fragments = 0;
  const overhead = channels.reduce((sum, ch) => sum + ch.header.length + 3, footer.length);
  if (overhead >= maxChars) {
    if (renderFooter().length <= maxChars) return renderFooter();
    const counts = result.coverage;
    const errors = (counts.channelErrors || 0) + (counts.detailErrors || 0) + (counts.pagesFailedOrSkipped || 0);
    return clipText('## Coverage\nerrors=' + errors + ' partial=' + (counts.partialItems || 0) + ' [truncated]\n', maxChars);
  }
  const alloc = allocateBudgets(needs, maxChars - overhead);
  const sections = channels.map(ch => {
    const blocks = formattedByChannel.get(ch.key);
    const limit = alloc[ch.key];
    const body = !limit ? '' : ch.error != null ? clipText(ch.error, limit)
      : (ch.spans && pageExcerpts(blocks, ch.spans, limit, ch.onVisible))
        ?? formatBudgetedBlocks(ch.items, (_item, idx) => blocks[idx], ch.summarize, limit, ch.onVisible);
    return ch.header + '\n' + body;
  });
  return [...sections, renderFooter()].join('\n\n');
}

function parsePositiveIntFlag(name, raw) {
  if (raw === undefined) return undefined;
  const trimmed = String(raw).trim();
  if (!/^\d+$/.test(trimmed)) throw new Error(`Invalid --${name}: expected positive integer`);
  const num = Number(trimmed);
  if (!Number.isSafeInteger(num) || num <= 0) throw new Error(`Invalid --${name}: expected positive integer`);
  return num;
}

function parseNonNegativeIntFlag(name, raw, fallback = 0) {
  if (raw === undefined) return fallback;
  const trimmed = String(raw).trim();
  if (!/^\d+$/.test(trimmed)) throw new Error(`Invalid --${name}: expected non-negative integer`);
  const num = Number(trimmed);
  if (!Number.isSafeInteger(num) || num < 0) throw new Error(`Invalid --${name}: expected non-negative integer`);
  return num;
}

async function main() {
  const { values: v } = parseArgs({
    options: {
      v2ex: { type: 'string', multiple: true },
      hn: { type: 'string', multiple: true },
      wearesellers: { type: 'string', multiple: true },
      'wearesellers-mode': { type: 'string', default: 'quick' },
      'wearesellers-must': { type: 'string' },
      'wearesellers-terms': { type: 'string' },
      url: { type: 'string', multiple: true },
      stdin: { type: 'boolean' },
      limit: { type: 'string' },
      since: { type: 'string' },
      until: { type: 'string' },
      timezone: { type: 'string' },
      sort: { type: 'string' },
      'min-replies': { type: 'string' },
      replies: { type: 'string' },
      comments: { type: 'string' },
      'preview-chars': { type: 'string' },
      mode: { type: 'string', default: 'spread' },
      'verify-counts': { type: 'boolean' },
      concurrency: { type: 'string', default: '4' },
      'max-chars': { type: 'string', default: '8000' },
      'page-max-chars': { type: 'string', default: '3000' },
      outline: { type: 'boolean' },
      tables: { type: 'boolean' },
      match: { type: 'string' },
      context: { type: 'string' },
      keyword: { type: 'string' },
      'no-cache': { type: 'boolean' },
      refresh: { type: 'boolean' },
      'cache-dir': { type: 'string' },
      json: { type: 'boolean' },
      help: { type: 'boolean' },
    },
  });
  if (v.help) {
    console.log(
      [
        'Usage: node scripts/research-batch.mjs [targets] [options]',
        'Targets: [--v2ex QUERY ...] [--hn QUERY ...] [--url URL ...] [--stdin]',
        'WeAreSellers: browser only. Legacy --wearesellers-mode, --wearesellers-must, --wearesellers-terms do not grant access.',
        'Discussion: [--limit N] [--since YYYY-MM-DD] [--until YYYY-MM-DD] [--timezone local|Asia/Shanghai] [--sort relevance|date|sumup|created] [--min-replies N] [--replies 10] [--comments 6] [--preview-chars N] [--mode spread|first|last|author|keyword|mixed|all] [--keyword TEXT] [--verify-counts]',
        'Text budget includes coverage. Detail errors keep partial output and set exit code 1.',
        'Pages & Output: [--concurrency 4] [--max-chars 8000] [--page-max-chars 3000] [--outline] [--tables] [--match REGEX] [--context N] [--no-cache] [--refresh] [--cache-dir DIR] [--json] [--help]',
      ].join('\n'),
    );
    return;
  }
  const limit = parsePositiveIntFlag('limit', v.limit);
  const minReplies = parseNonNegativeIntFlag('min-replies', v['min-replies'], 0);
  const replies = v.replies !== undefined ? parsePositiveIntFlag('replies', v.replies) : 10;
  const comments = v.comments !== undefined ? parsePositiveIntFlag('comments', v.comments) : 6;
  const previewChars = parsePositiveIntFlag('preview-chars', v['preview-chars']);
  const concurrency = parsePositiveIntFlag('concurrency', v.concurrency);
  const maxChars = parsePositiveIntFlag('max-chars', v['max-chars']);
  const pageMaxChars = parsePositiveIntFlag('page-max-chars', v['page-max-chars']);

  const spec = v.stdin
    ? JSON.parse(fs.readFileSync(0, 'utf8').replace(/^\uFEFF/, ''))
    : { v2ex: v.v2ex || [], hn: v.hn || [], wearesellers: v.wearesellers || [], urls: v.url || [] };
  const result = await runResearchBatch(spec, {
    limit,
    since: v.since,
    until: v.until,
    timezone: v.timezone,
    sort: v.sort,
    minReplies,
    replies,
    comments,
    previewChars,
    wearesellersMode: v['wearesellers-mode'],
    wearesellersMust: v['wearesellers-must'],
    wearesellersTerms: v['wearesellers-terms'],
    mode: v.mode,
    verifyCounts: Boolean(v['verify-counts']),
    concurrency,
    pageMaxChars,
    outline: Boolean(v.outline),
    tables: Boolean(v.tables),
    match: v.match,
    context: parseNonNegativeIntFlag('context', v.context, 1),
    keyword: v.keyword,
    useCache: !v['no-cache'],
    refresh: Boolean(v.refresh),
    cacheDir: v['cache-dir'],
  });
  if (v.json) {
    process.stdout.write(JSON.stringify(result, null, 2) + '\n');
  } else {
    process.stdout.write(formatResearchBatchText(result, maxChars));
  }
  if (result.coverage.channelErrors || result.coverage.detailErrors || result.coverage.pagesFailedOrSkipped) process.exitCode = 1;
}

if (isDirectRun(import.meta.url)) {
  timed('research-batch.total', main).catch((err) => {
    process.stderr.write(`research-batch error: ${err instanceof SyntaxError ? 'Invalid JSON input' : err.message}\n`);
    process.exitCode = 1;
  });
}
