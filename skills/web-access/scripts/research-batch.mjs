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

export async function runResearchBatch(spec, options = {}) {
  const v2exQueries = (spec.v2ex || []).map((q) => String(q).trim()).filter(Boolean);
  const hnQueries = (spec.hn || []).map((q) => String(q).trim()).filter(Boolean);
  const urls = (spec.urls || []).map((u) => String(u).trim()).filter(Boolean);
  if (!v2exQueries.length && !hnQueries.length && !urls.length) {
    throw new Error('Expected at least one --v2ex, --hn, or --url target');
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
        minReplies: options.minReplies ?? 0,
        repliesPerTopic: options.replies ?? 10,
        verifyCounts: Boolean(options.verifyCounts),
        mode: options.mode || 'spread',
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
        comments: options.comments ?? 6,
        mode: options.mode || 'spread',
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

export function formatResearchBatchText(result, maxChars = 8000) {
  const active = ['v2ex', 'hn', 'pages'].filter((k) => result[k] || result.errors?.[k]);
  const perChannel = active.length ? Math.max(1200, Math.floor((maxChars - 300) / active.length)) : maxChars;
  const sections = [];

  if (result.v2ex) {
    const body = formatBudgetedBlocks(
      result.v2ex.topics,
      formatV2exTopicText,
      (t) => `- [${t.id}] (${t.replies}r) ${t.title} | ${t.url}`,
      perChannel,
    );
    sections.push(`## V2EX (topics=${result.v2ex.topics.length}, deduped=${result.v2ex.deduped ?? 0})\n${body}`);
  } else if (result.errors?.v2ex) {
    sections.push(`## V2EX Error\n${result.errors.v2ex}`);
  }

  if (result.hn) {
    const body = formatBudgetedBlocks(
      result.hn,
      formatHnItemText,
      (it) => `- [${it.id}] (${it.points}pt/${it.numComments ?? '?'}c) ${it.title} | ${it.url}`,
      perChannel,
    );
    sections.push(`## Hacker News (items=${result.hn.length})\n${body}`);
  } else if (result.errors?.hn) {
    sections.push(`## Hacker News Error\n${result.errors.hn}`);
  }

  if (result.pages) {
    const body = formatBudgetedBlocks(
      result.pages.pages,
      formatPageBlock,
      (p) => `- [#${p.id}] ${p.title || p.source} | ${p.url || p.source}`,
      perChannel,
    );
    sections.push(`## Pages (returned=${result.pages.coverage.returned}/${result.pages.coverage.inputs})\n${body}`);
  } else if (result.errors?.pages) {
    sections.push(`## Pages Error\n${result.errors.pages}`);
  }

  sections.push(`## Coverage\n${JSON.stringify(result.coverage)}`);
  return sections.join('\n\n') + '\n';
}

async function main() {
  const { values: v } = parseArgs({
    options: {
      v2ex: { type: 'string', multiple: true },
      hn: { type: 'string', multiple: true },
      url: { type: 'string', multiple: true },
      stdin: { type: 'boolean' },
      limit: { type: 'string' },
      since: { type: 'string' },
      'min-replies': { type: 'string' },
      replies: { type: 'string' },
      comments: { type: 'string' },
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
      'node scripts/research-batch.mjs [--v2ex QUERY ...] [--hn QUERY ...] [--url URL ...] [--stdin] [--replies 10] [--comments 6] [--limit 6] [--since YYYY-MM-DD] [--min-replies 5] [--verify-counts] [--mode spread] [--concurrency 4] [--max-chars 8000] [--no-cache] [--json]',
    );
    return;
  }
  const spec = v.stdin
    ? JSON.parse(fs.readFileSync(0, 'utf8').replace(/^\uFEFF/, ''))
    : { v2ex: v.v2ex || [], hn: v.hn || [], urls: v.url || [] };
  const result = await runResearchBatch(spec, {
    limit: v.limit ? Number(v.limit) : undefined,
    since: v.since,
    minReplies: v['min-replies'] ? Number(v['min-replies']) : 0,
    replies: v.replies ? Number(v.replies) : 10,
    comments: v.comments ? Number(v.comments) : 6,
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
