#!/usr/bin/env node
// Cross-source concurrent public fetcher: fans out V2EX, HN, and static URLs in parallel
// with per-source rate limiting, deduplication, and unified character budgeting.

import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { parseArgs } from 'node:util';
import {
  formatBudgetedBlocks,
  formatHnItemText,
  formatV2exTopicText,
  searchHackerNews,
  searchV2ex,
} from './fetch-clean.mjs';
import { collectPages } from './collect-pages.mjs';
import { runSurvey } from './seller-survey.mjs';
import { parseSearchResultHtml, parseQuestionStaticHtml } from './wearesellers-scan.mjs';

function checkWearesellersBrowserOnly() {
  const baseDir = process.argv[1] ? path.dirname(path.resolve(process.argv[1])) : path.dirname(fileURLToPath(import.meta.url));
  const policy = path.resolve(baseDir, '../references/site-patterns/wearesellers.com.md');
  try {
    if (/^browser_only: true\s*$/m.test(fs.readFileSync(policy, 'utf8'))) {
      throw new Error('Browser only: use survey-js or comments-js in the local browser');
    }
  } catch (err) {
    if (err?.message?.startsWith('Browser only:')) throw err;
  }
}

export async function runResearchBatch(spec, options = {}) {
  const v2exQueries = (spec.v2ex || []).map((q) => String(q).trim()).filter(Boolean);
  const hnQueries = (spec.hn || []).map((q) => String(q).trim()).filter(Boolean);
  const wearesellersQueries = (spec.wearesellers || []).map((q) => String(q).trim()).filter(Boolean);
  const urls = (spec.urls || []).map((u) => String(u).trim()).filter(Boolean);
  if (!v2exQueries.length && !hnQueries.length && !wearesellersQueries.length && !urls.length) {
    throw new Error('Expected at least one --v2ex, --hn, --wearesellers, or --url target');
  }

  const concurrency = Math.max(1, Math.min(8, Number(options.concurrency || 4)));
  const tasks = [];
  const keys = [];

  if (v2exQueries.length) {
    keys.push('v2ex');
    tasks.push(
      searchV2ex(v2exQueries, {
        limit: options.limit ?? 6,
        since: options.since ?? '',
        sort: options.sort === 'date' ? 'created' : options.sort || 'sumup',
        minReplies: options.minReplies ?? 0,
        repliesPerTopic: options.replies ?? 10,
        verifyCounts: Boolean(options.verifyCounts),
        mode: options.mode || 'spread',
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
        sort: options.sort === 'created' ? 'date' : options.sort === 'date' ? 'date' : 'relevance',
        comments: options.comments ?? 6,
        mode: options.mode || 'spread',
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
        checkWearesellersBrowserOnly();
        const raw = await runSurvey(
          'survey',
          {
            queries: wearesellersQueries.join(','),
            mode: options.wearesellersMode || 'quick',
            ...(options.wearesellersMust ? { must: options.wearesellersMust } : {}),
            ...(options.wearesellersTerms ? { terms: options.wearesellersTerms } : {}),
            ...(options.useCache === false ? { 'no-cache': true } : {}),
            ...(options.refresh ? { refresh: true } : {}),
            ...(options.cacheDir ? { 'cache-dir': options.cacheDir } : {}),
          },
          [parseSearchResultHtml, parseQuestionStaticHtml],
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
        match: options.match || null,
        timeoutMs: options.timeoutMs,
      }),
    );
  }

  const settled = await Promise.allSettled(tasks);
  const out = { errors: {} };
  for (let i = 0; i < keys.length; i++) {
    const key = keys[i];
    if (settled[i].status === 'fulfilled') {
      out[key] = settled[i].value;
    } else {
      out.errors[key] = settled[i].reason?.message || String(settled[i].reason);
    }
  }

  const coverage = {
    v2exQueries: v2exQueries.length,
    v2exTopics: out.v2ex?.topics?.length ?? 0,
    v2exRepliesReturned: (out.v2ex?.topics || []).reduce((s, t) => s + (t.returned || 0), 0),
    v2exDeduped: out.v2ex?.deduped ?? 0,
    hnQueries: hnQueries.length,
    hnItems: out.hn?.length ?? 0,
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
  return { ...out, coverage };
}

function formatPageBlock(page) {
  const head = `=== [PAGE ${page.status ?? 'ERR'}] ${page.title || page.source || ''} ===\nURL: ${page.url || page.source || ''}`;
  if (page.sameUrlAs) return `${head}\n[sameUrlAs #${page.sameUrlAs}]`;
  if (page.sameContentAs) return `${head}\n[sameContentAs #${page.sameContentAs}]`;
  if (page.error) return `${head}\nError: ${page.error}`;
  const note = page.similarTo ? ` | similarTo=#${page.similarTo}` : '';
  return `${head}\nCache: ${page.fromCache ? 'HIT' : 'MISS'} | Chars: ${page.selectedChars ?? page.text?.length ?? 0}${note}\n${page.text || ''}`;
}

function formatWearesellersBlock(item) {
  const url = `https://www.wearesellers.com/question/${item.id}`;
  const head = `=== [${item.date || 'unknown'}] (${item.replies ?? 0}r | score=${item.score}${item.dissent ? ' | dissent' : ''}) ${item.title} ===\nURL: ${url}`;
  return item.excerpt ? `${head}\nOP: ${item.excerpt}` : head;
}

function allocateBudgets(needs, totalBudget) {
  const keys = Object.keys(needs);
  if (!keys.length) return {};
  const alloc = {};
  let remaining = Math.max(1200, totalBudget);
  let pending = [...keys];
  while (pending.length) {
    const share = Math.max(600, Math.floor(remaining / pending.length));
    const small = pending.filter((k) => needs[k] <= share);
    if (!small.length) {
      for (const k of pending) alloc[k] = share;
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

  const needs = {};
  for (const ch of channels) {
    const rawLen = ch.items.map(ch.format).join('\n\n').length;
    needs[ch.key] = Math.max(120, rawLen);
  }
  const alloc = allocateBudgets(needs, maxChars - 350);

  const sections = [];
  for (const key of ['v2ex', 'hn', 'wearesellers', 'pages']) {
    const ch = channels.find((c) => c.key === key);
    if (ch) {
      const body = formatBudgetedBlocks(ch.items, ch.format, ch.summarize, alloc[key]);
      sections.push(`${ch.header}\n${body}`);
    } else if (result.errors?.[key]) {
      const label =
        key === 'v2ex' ? 'V2EX' : key === 'hn' ? 'Hacker News' : key === 'wearesellers' ? 'WeAreSellers' : 'Pages';
      sections.push(`## ${label} Error\n${result.errors[key]}`);
    }
  }

  sections.push(`## Coverage\n${JSON.stringify(result.coverage)}`);
  return sections.join('\n\n') + '\n';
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
      'no-cache': { type: 'boolean' },
      refresh: { type: 'boolean' },
      'cache-dir': { type: 'string' },
      json: { type: 'boolean' },
      help: { type: 'boolean' },
    },
  });
  if (v.help) {
    console.log(
      'node scripts/research-batch.mjs [--v2ex QUERY ...] [--hn QUERY ...] [--wearesellers QUERY ...] [--url URL ...] [--stdin] [--replies 10] [--comments 6] [--limit 6] [--since YYYY-MM-DD] [--sort relevance|date|sumup|created] [--min-replies 5] [--preview-chars N] [--verify-counts] [--mode spread] [--concurrency 4] [--max-chars 8000] [--no-cache] [--json]',
    );
    return;
  }
  const spec = v.stdin
    ? JSON.parse(fs.readFileSync(0, 'utf8').replace(/^\uFEFF/, ''))
    : { v2ex: v.v2ex || [], hn: v.hn || [], wearesellers: v.wearesellers || [], urls: v.url || [] };
  const result = await runResearchBatch(spec, {
    limit: v.limit ? Number(v.limit) : undefined,
    since: v.since,
    sort: v.sort,
    minReplies: v['min-replies'] ? Number(v['min-replies']) : 0,
    replies: v.replies ? Number(v.replies) : 10,
    comments: v.comments ? Number(v.comments) : 6,
    previewChars: v['preview-chars'] ? Number(v['preview-chars']) : undefined,
    wearesellersMode: v['wearesellers-mode'],
    wearesellersMust: v['wearesellers-must'],
    wearesellersTerms: v['wearesellers-terms'],
    mode: v.mode,
    verifyCounts: Boolean(v['verify-counts']),
    concurrency: Number(v.concurrency),
    pageMaxChars: Number(v['page-max-chars']),
    outline: Boolean(v.outline),
    tables: Boolean(v.tables),
    match: v.match,
    useCache: !v['no-cache'],
    refresh: Boolean(v.refresh),
    cacheDir: v['cache-dir'],
  });
  if (v.json) {
    process.stdout.write(JSON.stringify(result, null, 2) + '\n');
  } else {
    process.stdout.write(formatResearchBatchText(result, Number(v['max-chars'])));
  }
  if (result.coverage.channelErrors || result.coverage.pagesFailedOrSkipped) process.exitCode = 1;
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
  main().catch((err) => {
    process.stderr.write(`research-batch error: ${err instanceof SyntaxError ? 'Invalid JSON input' : err.message}\n`);
    process.exit(1);
  });
}
