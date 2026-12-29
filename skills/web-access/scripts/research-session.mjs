#!/usr/bin/env node
// One public search batch OR one public page batch, then read-only commands.
// The snapshot never goes to disk. There is no listener or shared session ID.
import { createInterface } from 'node:readline';
import { runSearch } from './search-api.mjs';
import { collectPages } from './collect-pages.mjs';
import { isDirectRun } from './user-data.mjs';

const LIMIT = 7200;
const size = x => JSON.stringify(x).length;

function preview(value, max) {
  const text = String(value || '');
  if (text.length <= max) return text;
  const end = /[\uD800-\uDBFF]/.test(text[max - 1]) ? max - 1 : max;
  return text.slice(0, end) + '…';
}

// Return a cursor instead of silently dropping late results or source metadata.
function windowOf(items, start, field, extra = {}) {
  if (!Number.isInteger(start) || start < 1 || start > Math.max(1, items.length))
    throw Error('Invalid starting record');
  const result = { ...extra, total: items.length, [field]: [], next: null };
  let used = size(result) + 32;
  for (let i = start - 1; i < items.length; i++) {
    const cost = size(items[i]) + 1;
    if (used + cost > LIMIT) {
      result.next = i + 1;
      break;
    }
    result[field].push(items[i]);
    used += cost;
  }
  return result;
}

export function snapshot(data) {
  const records = [];
  let info;
  if (data.pages) {
    info = { coverage: data.coverage };
    for (const page of data.pages) records.push(page);
  } else {
    const searches = data.searches ?? [{ id: 1, ...data }];
    const summary = searches.map(({ id, results, ...status }) => {
      for (const row of results) records.push({ ...row, id: records.length + 1, search: id });
      return { id, count: results.length, ...status };
    });
    info = { order: data.order ?? [1], searches: summary };
  }
  const index = records.map(row => ({
    id: row.id, search: row.search, host: preview(URL.parse(row.url || row.source)?.hostname, 120),
    title: preview(row.title, 90), pageType: row.pageType, providers: row.providers,
    preview: preview(row.snippet || row.text, 100), sameUrlAs: row.sameUrlAs,
    sameContentAs: row.sameContentAs, issue: row.issue, error: preview(row.error, 90) || undefined,
  }));
  // Reuse the last serialized record while paging a large body.
  let previous, encoded;
  return function view(cmd = { index: 1 }) {
    if (cmd.info === true) {
      if (!info.searches) return info;
      return windowOf(info.searches, cmd.start ?? 1, 'searches', { order: info.order });
    }
    if (cmd.find !== undefined) {
      if (typeof cmd.find !== 'string' || !cmd.find.trim() || cmd.find.length > 200)
        throw Error('Expected a short literal term');
      const needle = cmd.find.toLowerCase();
      const hits = records.filter(row =>
        [row.title, row.snippet, row.text].some(s => s?.toLowerCase().includes(needle)));
      const ids = hits.map(row => row.id);
      if (!cmd.context) return { ids };
      const excerpts = hits.map(row => {
        const body = row.text || row.snippet || '';
        const at = body.toLowerCase().indexOf(needle);
        return { id: row.id, title: preview(row.title, 90),
          context: at < 0 ? undefined : preview(body.slice(Math.max(at - 120, 0)), 480) };
      });
      return windowOf(excerpts, cmd.start ?? 1, 'matches', { ids });
    }
    if (cmd.index !== undefined) {
      const extra = cmd.index === 1 && size(info) < 3200 ? info : { moreInfo: true };
      return windowOf(index, cmd.index, 'index', extra);
    }
    const ids = cmd.read === 'all' ? records.map(row => row.id)
      : Array.isArray(cmd.read) ? cmd.read : [cmd.read];
    if (!ids.length || ids.length > records.length ||
        !ids.every(id => Number.isInteger(id) && id >= 1 && id <= records.length))
      throw Error('Invalid record ID');
    const rows = ids.map(id => records[id - 1]);
    const start = cmd.start ?? 1;
    if (!Number.isInteger(start) || start < 1 || start > rows.length) throw Error('Invalid start');
    if (cmd.offset === undefined) {
      const result = windowOf(rows, start, 'records');
      if (result.records.length) return result;
    }

    // A record larger than the output budget is sliced as serialized JSON.
    // Concatenating the decoded parts restores even very long URLs and tables.
    const record = rows[start - 1];
    if (record !== previous) {
      previous = record;
      encoded = JSON.stringify(record);
    }
    const text = encoded;
    const offset = cmd.offset ?? 0;
    if (!Number.isInteger(offset) || offset < 0 || offset >= text.length ||
        /[\uDC00-\uDFFF]/.test(text[offset])) throw Error('Invalid offset');
    let end = Math.min(offset + 6200, text.length);
    while (size(text.slice(offset, end)) > LIMIT - 200) end -= 512;
    if (/[\uD800-\uDBFF]/.test(text[end - 1])) end--;
    return { id: record.id, part: text.slice(offset, end), offset,
      nextOffset: end < text.length ? end : null, next: start < rows.length ? start + 1 : null };
  };
}

export async function startSnapshot(input) {
  if (!input || typeof input !== 'object') throw Error('Expected a batch');
  if (!Object.hasOwn(input, 'urls')) return snapshot(await runSearch(input));
  if (Object.keys(input).some(key => !['urls', 'noCache', 'refresh'].includes(key)) ||
      [input.noCache, input.refresh].some(x => x !== undefined && typeof x !== 'boolean') ||
      (input.noCache && input.refresh) || !Array.isArray(input.urls) ||
      !input.urls.length || input.urls.length > 12) throw Error('Use 1–12 public URLs only');
  return snapshot(await collectPages(input.urls, {
    maxChars: Number.MAX_SAFE_INTEGER, useCache: input.noCache !== true, refresh: input.refresh === true,
  }));
}

async function main() {
  const lines = createInterface({ input: process.stdin, terminal: false, crlfDelay: Infinity });
  let view, timer;
  const expire = () => { lines.close(); process.stdin.pause(); };
  function reset() {
    clearTimeout(timer);
    timer = setTimeout(expire, 5 * 60_000);
    timer.unref();
  }
  reset();
  for await (const line of lines) {
    clearTimeout(timer);
    try {
      const cmd = JSON.parse(line);
      if (cmd?.close === true) break;
      if (!view) {
        view = await startSnapshot(cmd);
        console.log(JSON.stringify(view()));
      } else {
        console.log(JSON.stringify(view(cmd)));
      }
    } catch (err) {
      console.log(JSON.stringify({ error: err instanceof SyntaxError ? 'Invalid JSON' : err.message,
        providers: err.providers }));
    }
    reset();
  }
  clearTimeout(timer);
  expire();
}

if (isDirectRun(import.meta.url)) await main();
