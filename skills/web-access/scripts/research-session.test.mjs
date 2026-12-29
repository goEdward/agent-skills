import assert from 'node:assert/strict';
import { test } from 'node:test';
import { runSearch, searchWeb } from './search-api.mjs';
import { snapshot, startSnapshot } from './research-session.mjs';

function result(title, status = 200) {
  return { ok: status === 200, status, json: async () => ({
    results: [{ title, url: 'https://example.org/item', snippet: '价格 / exceptions 🧩' }],
  }) };
}

test('validate all entries before network and reject conflicting scopes', async () => {
  let n = 0;
  const config = { fetchImpl: async () => { n++; return result('ok'); } };
  for (const input of [
    { queries: ['ok', 'site:linux.do keyword'] }, { queries: ['ok', 'https://example.org'] },
    { queries: ['ok', 'site:wearesellers.com topic'] }, { queries: ['ok', ''] },
    { queries: [{ query: 'ok', site: 'elsewhere.test' }], site: 'example.org' },
    { queries: ['ok'], concurrency: 99 }, { queries: Array(13).fill('ok') },
    { queries: [{ query: 'ok', provider: 'deep' }] },
  ]) await assert.rejects(runSearch(input, config));
  assert.equal(n, 0);
});

test('batch coalesces exact requests, preserves result order, caps query concurrency', async () => {
  let active = 0, peak = 0, calls = 0;
  const input = { queries: ['site:example.org 甲', '乙', { query: '甲', site: 'EXAMPLE.ORG' }, '甲'] };
  const out = await runSearch(input, { fetchImpl: async (_, { body }) => {
    peak = Math.max(peak, ++active);
    calls++;
    const { query, site } = JSON.parse(body);
    await new Promise(done => setTimeout(done, site ? 20 : 1));
    active--;
    return result(query + (site || ''));
  } });
  assert.equal(peak, 2);
  assert.equal(calls, 3);
  assert.deepEqual(out.order, [1,2,1,3]);
  assert.deepEqual(out.searches.map(s => s.results[0].title), ['甲example.org','乙','甲']);
  assert.equal(out.failed, 0);
});

test('429 stops later requests to that provider only and reports skipped separately', async () => {
  const calls = [];
  const data = await runSearch({ queries: ['a','b','c'], concurrency: 1 },
    { exaKey: 'demo', fetchImpl: async url => {
      calls.push(url);
      return result('ok', url.includes('keenable') ? 429 : 200);
    } });
  assert.equal(calls.length, 4);
  assert.equal(data.searches[0].errors[0].status, 429);
  assert.equal(data.searches[1].errors[0].reason, 'skipped');
  assert.ok(data.searches.every(s => s.results.length === 1));
});

test('preserves per-query status without echoing credentials or merging different queries', async () => {
  const config = { fetchImpl: async (_, opts) => result('ok', JSON.parse(opts.body).query === 'bad' ? 503 : 200) };
  const data = await runSearch({ queries: ['bad', 'good'] }, config);
  assert.equal(data.failed, 1);
  assert.equal(data.searches[0].errors[0].status, 503);
  const original = await searchWeb('good', config);
  assert.deepEqual(data.searches[1].results, original.results);
  const get = snapshot(data);
  assert.deepEqual(get({ find: 'EXCEPTIONS' }).ids, [1]);
  assert.equal(get({ read: 1 }).records[0].search, 2);
  assert.equal(get().searches[0].failed, true);
});

test('index and record pagination preserve every source, body and warning', () => {
  const pages = Array.from({ length: 60 }, (_, i) => ({
    id: i+1, url: 'https://example.org/' + i, title: '示例'.repeat(70),
    text: '👋'.repeat(600) + (i === 4 ? '\n"\\'.repeat(7000) + 'exception' : ''),
    warnings: ['check table'],
  }));
  const get = snapshot({ pages, coverage: { inputs: pages.length } });
  const found = [];
  let start = 1;
  while (start) {
    const out = get({ index: start });
    assert.ok(JSON.stringify(out).length <= 7200);
    found.push(...out.index.map(x => x.id));
    start = out.next;
  }
  assert.deepEqual(found, pages.map(r => r.id));
  assert.deepEqual(get({ find: 'exception' }).ids, [5]);
  const restored = [];
  start = 1;
  while (start) {
    let out = get({ read: found, start });
    assert.ok(JSON.stringify(out).length <= 7200);
    if (out.records) restored.push(...out.records);
    else {
      let text = out.part;
      while (out.nextOffset !== null) {
        out = get({ read: found, start, offset: out.nextOffset });
        assert.ok(JSON.stringify(out).length <= 7200);
        text += out.part;
      }
      restored.push(JSON.parse(text));
    }
    start = out.next;
  }
  assert.deepEqual(restored, pages);
  assert.throws(() => get({ read: 0 }));
  assert.throws(() => get({ read: 1, offset: -1 }));
});

test('public pages keep site restrictions and existing duplicate handling', async () => {
  const view = await startSnapshot({ urls: ['https://linux.do/t/topic/1','https://127.0.0.1/'], noCache: true });
  assert.equal(view().coverage.failedOrSkipped, 2);
  await assert.rejects(startSnapshot({ urls: [], queries: ['topic'] }));
});

test('locate an exception beyond the preview and recover the original independently', () => {
  const text = '甲'.repeat(30000) + '不同费率例外' + '乙'.repeat(5000);
  const get = snapshot({ pages: [{ id: 1, text }], coverage: {} });
  assert.ok(!get().index[0].preview.includes('例外'));
  assert.match(get({ find: '例外', context: true }).matches[0].context, /不同费率例外/);
  assert.equal(get({ read: 'all' }).id, 1);
  assert.throws(() => get({ read: 1, start: 3, offset: 0 }));
});

test('empty input, invalid flags and mixed modes cannot cause broad searches', async () => {
  await assert.rejects(startSnapshot({ urls: ['https://example.org'], noCache: 'false' }));
  await assert.rejects(runSearch({ queries: ['topic'], sites: ['example.org'] }));
  await assert.rejects(runSearch({ queries: [{ query: 'topic', site: null }] }));
});

test('CLI stays read-only after the first batch and terminates on close', async () => {
  const { spawnSync } = await import('node:child_process');
  const { fileURLToPath } = await import('node:url');
  const cmd = fileURLToPath(new URL('./research-session.mjs', import.meta.url));
  const input = ['{', { urls: ['https://127.0.0.1/'], noCache: true },
    { urls: ['https://localhost/'] }, { read: 1 }, { close: true }, { info: true }]
    .map(line => typeof line === 'string' ? line : JSON.stringify(line)).join('\n');
  const proc = spawnSync(process.execPath, [cmd], { input, encoding: 'utf8', timeout: 10000 });
  assert.equal(proc.status, 0);
  const lines = proc.stdout.trim().split('\n').map(line => JSON.parse(line));
  assert.equal(lines.length, 4);
  assert.equal(lines[0].error, 'Invalid JSON');
  assert.equal(lines[1].coverage.failedOrSkipped, 1);
  assert.equal(lines[2].error, 'Invalid record ID');
  assert.ok(lines[3].records[0].error);
});
