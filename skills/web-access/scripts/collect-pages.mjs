#!/usr/bin/env node
import fs from 'node:fs';
import { timed } from './lib/timing.mjs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { parseArgs } from 'node:util';
import { fetchCleanPage, validateFetchUrl } from './fetch-clean.mjs';
import { safeResolveUrl, REDIRECT_BROKERS } from './lib/http-client.mjs';
import { defaultCacheDir, prepareCache } from './lib/cache.mjs';
import { classifyUrlForJina, redactUrl } from './url-safety.mjs';
import { similar } from './lib/dedupe.mjs';




export async function collectPages(urls, { concurrency = 4, dedupe = true, resolveOnly = false, ...opts } = {}) {
  if (!Array.isArray(urls) || urls.length > 100 || !urls.every((u) => typeof u === 'string'))
    throw Error('Expected a JSON array of up to 100 public URLs');
  if (!Number.isInteger(concurrency) || concurrency < 1 || concurrency > 8)
    throw Error('Concurrency must be 1–8');
  const pages = [],
    seen = new Map(),
    groups = new Map();
  for (const raw of urls) {
    const row = { id: pages.length + 1 };
    pages.push(row);
    try {
      const u = validateFetchUrl(raw);
      if (!classifyUrlForJina(raw).ok) throw Error('Requires individual private review');
      u.hash = '';
      row.source = redactUrl(u.href);
      if (seen.has(u.href)) {
        row.sameUrlAs = seen.get(u.href);
        continue;
      }
      seen.set(u.href, row.id);
      const bucket = REDIRECT_BROKERS.has(u.hostname.toLowerCase()) ? `redirect:${row.id}` : u.hostname.toLowerCase();
      if (!groups.has(bucket)) groups.set(bucket, []);
      groups.get(bucket).push({ url: u.href, row });
    } catch (e) {
      row.error = e.code || e.message;
    }
  }
  const cachePrepared = resolveOnly || opts.useCache === false ? false : prepareCache(opts.cacheDir ?? defaultCacheDir());
  const pending = groups.values();
  const blockedHosts = new Set();
  async function worker() {
    for (const group of pending) {
      let blocked = false;
      for (const { url, row } of group) {
        if (blocked) {
          row.error = 'Skipped after access restriction';
          continue;
        }
        try {
          if (resolveOnly) {
            const resolved = await safeResolveUrl(url, { allowPrivate: false, blockedHosts });
            if (resolved.ok) row.resolvedUrl = resolved.url;
            row.status = resolved.status;
            row.hops = resolved.hops;
            if (!resolved.ok) {
              row.error = resolved.issue || `http_${resolved.status}`;
              blocked = [401, 403, 429].includes(resolved.status);
            }
            continue;
          }
          const { cacheFile, ...page } = await fetchCleanPage(url, {
            ...opts,
            cachePrepared, blockedHosts,
            allowPrivate: false,
            fingerprint: dedupe,
          });
          Object.assign(row, page);
          if (page.issue) {
            row.error = page.issue;
            delete row.text;
            blocked = [401, 403, 429].includes(page.status) || page.issue === 'possible_access_wall';
          }
        } catch (e) {
          row.error = e.code || e.message;
        }
      }
    }
  }
  await Promise.all(Array.from({ length: Math.min(groups.size, concurrency) }, worker));
  const hashes = new Map(),
    samples = [];
  const coverage = {
    inputs: urls.length,
    uniqueUrls: seen.size,
    successful: 0,
    cacheHits: 0,
    failedOrSkipped: 0,
    duplicates: 0,
    similar: 0,
    returned: 0,
    truncated: 0,
  };
  for (const page of pages) {
    const sig = page.fingerprint;
    delete page.fingerprint;
    if (page.sameUrlAs) continue;
    if (page.error) {
      coverage.failedOrSkipped++;
      continue;
    }
    coverage.successful++;
    if (page.fromCache) coverage.cacheHits++;
    if (sig) {
      if (hashes.has(sig.digest)) {
        page.sameContentAs = hashes.get(sig.digest);
        delete page.text;
        coverage.duplicates++;
        continue;
      }
      hashes.set(sig.digest, page.id);
      const candidate = samples.find((s) => similar(s.sample, sig.sample));
      if (candidate) {
        page.similarTo = candidate.id;
        coverage.similar++;
      }
      samples.push({ id: page.id, sample: sig.sample });
    }
    if (page.text) coverage.returned++;
    if (page.truncated) coverage.truncated++;
  }
  return { pages, coverage };
}

export function parseUrlInput(rawText) {
  const trimmed = String(rawText ?? '').replace(/^\uFEFF/, '').trim();
  if (!trimmed) return [];
  if (trimmed.startsWith('[')) return JSON.parse(trimmed);
  return trimmed
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter((line) => line && !line.startsWith('#'));
}

async function main() {
  const { values: v, positionals } = parseArgs({
    allowPositionals: true,
    options: {
      input: { type: 'string' },
      stdin: { type: 'boolean' },
      format: { type: 'string', default: 'json' },
      concurrency: { type: 'string', default: '4' },
      dedupe: { type: 'boolean', default: true },
      'no-dedupe': { type: 'boolean' },
      'no-cache': { type: 'boolean' },
      refresh: { type: 'boolean' },
      'max-chars': { type: 'string', default: '8000' },
      'cache-dir': { type: 'string' },
      outline: { type: 'boolean' },
      tables: { type: 'boolean' },
      match: { type: 'string' },
      'resolve-only': { type: 'boolean' },
      help: { type: 'boolean' },
    },
  });
  if (v.help)
    return console.log(
      'node scripts/collect-pages.mjs [url1 url2 ...] [--input urls.json | --stdin] [--resolve-only] [--concurrency 4] [--format json|jsonl] [--dedupe|--no-dedupe] [--outline|--tables|--match REGEX] [--max-chars N] [--refresh|--no-cache]',
    );
  if (!['json', 'jsonl'].includes(v.format)) throw Error('Expected valid format (json|jsonl)');
  let urls;
  if (v.input) {
    urls = parseUrlInput(fs.readFileSync(v.input, 'utf8'));
  } else if (v.stdin) {
    urls = parseUrlInput(fs.readFileSync(0, 'utf8'));
  } else if (positionals.length) {
    urls = positionals;
  } else {
    throw Error('Expected positional URLs, --input <file>, or --stdin');
  }
  const result = await collectPages(urls, {
    concurrency: Number(v.concurrency),
    dedupe: !v['no-dedupe'],
    resolveOnly: v['resolve-only'],
    useCache: !v['no-cache'],
    refresh: v.refresh,
    maxChars: Number(v['max-chars']),
    cacheDir: v['cache-dir'],
    outline: v.outline,
    tables: v.tables,
    match: v.match,
  });
  if (v.format === 'json') console.log(JSON.stringify(result));
  else {
    for (const page of result.pages) console.log(JSON.stringify(page));
    console.log(JSON.stringify({ coverage: result.coverage }));
  }
  if (result.coverage.failedOrSkipped) process.exitCode = 1;
}
function isDirectRun() {
  if (!process.argv[1]) return false;
  try {
    return fs.realpathSync(path.resolve(process.argv[1])) === fs.realpathSync(fileURLToPath(import.meta.url));
  } catch {
    return path.resolve(process.argv[1]) === fileURLToPath(import.meta.url);
  }
}
if (isDirectRun())
  timed('collect-pages.total', main).catch((e) => {
    console.error(e instanceof SyntaxError ? 'Invalid JSON input' : e.message);
    process.exitCode = 1;
  });
