import test from 'node:test';
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { allocateBudgets, formatResearchBatchText, runResearchBatch } from './research-batch.mjs';

const SCRIPT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), 'research-batch.mjs');

test('runResearchBatch fans out V2EX, HN, and static pages concurrently and isolates channel errors', async (t) => {
  let activeChannels = 0,
    maxActiveChannels = 0;
  t.mock.method(globalThis, 'fetch', async (url) => {
    activeChannels++;
    maxActiveChannels = Math.max(maxActiveChannels, activeChannels);
    await new Promise((r) => setTimeout(r, 15));
    activeChannels--;

    if (url.includes('sov2ex.com/api/search')) {
      return Response.json({
        total: 1,
        hits: [{ _source: { id: 501, title: 'Mac Gateway', replies: 4, member: 'op', content: 'test' } }],
      });
    }
    if (url.includes('v2ex.com/api/topics/show.json')) {
      return Response.json([{ id: 501, title: 'Mac Gateway', replies: 4, member: { username: 'op' }, content: 'body' }]);
    }
    if (url.includes('v2ex.com/api/replies/show.json')) {
      return Response.json([{ id: 1, member: { username: 'u1' }, content: 'Surge works great' }]);
    }
    if (url.includes('hn.algolia.com/api/v1/search')) {
      return new Response('upstream error', { status: 502 });
    }
    if (url.startsWith('https://docs.example.org/')) {
      return new Response('<html><head><title>Gateway Guide</title></head><body><main><p>Use VM Gateway.</p></main></body></html>', {
        headers: { 'Content-Type': 'text/html; charset=utf-8' },
      });
    }
    return new Response('not found', { status: 404 });
  });

  const result = await runResearchBatch(
    {
      v2ex: ['mac gateway', 'mac mini gateway'],
      hn: ['mac gateway'],
      urls: ['https://docs.example.org/gateway'],
    },
    { useCache: false, replies: 5, concurrency: 4 },
  );

  assert.ok(maxActiveChannels >= 2, `expected concurrent fan-out, got ${maxActiveChannels}`);
  assert.equal(result.coverage.v2exTopics, 1);
  assert.equal(result.coverage.v2exDeduped, 1);
  assert.equal(result.coverage.pagesReturned, 1);
  assert.equal(result.coverage.channelErrors, 1);
  assert.match(result.errors.hn, /502/);

  const text = formatResearchBatchText(result, 4000);
  assert.match(text, /## V2EX/);
  assert.match(text, /## Hacker News Error/);
  assert.match(text, /## Pages/);
  assert.match(text, /## Coverage/);
});

test('research-batch CLI help and empty input error', () => {
  const help = execFileSync(process.execPath, [SCRIPT, '--help'], { encoding: 'utf8', stdio: 'pipe' });
  assert.match(help, /research-batch\.mjs/);
  assert.throws(
    () => execFileSync(process.execPath, [SCRIPT], { encoding: 'utf8', stdio: 'pipe' }),
    (err) => err.status === 1 && /Expected at least one/.test(err.stderr),
  );
});

test('formatResearchBatchText redistributes unused channel budget and forwards since/sort to HN', async (t) => {
  const seenUrls = [];
  t.mock.method(globalThis, 'fetch', async (url) => {
    seenUrls.push(String(url));
    if (url.includes('hn.algolia.com/api/v1/search_by_date')) {
      return Response.json({
        hits: [
          { objectID: '1', created_at: '2026-09-02', title: 'Long HN Thread', points: 100, num_comments: 2 },
        ],
      });
    }
    if (url.includes('hn.algolia.com/api/v1/items/1')) {
      return Response.json({
        id: 1, type: 'story', children: [
          { id: 10, author: 'a', created_at: '2026-09-03', text: 'Detailed technical comment '.repeat(25) },
          { id: 11, author: 'b', created_at: '2026-09-03', text: 'Second detailed comment '.repeat(25) },
        ],
      });
    }
    if (url.startsWith('https://short.example.org/')) {
      return new Response('<title>Short</title><main><p>Hi</p></main>', {
        headers: { 'Content-Type': 'text/html; charset=utf-8' },
      });
    }
    return new Response('not found', { status: 404 });
  });

  const result = await runResearchBatch(
    { hn: ['muse'], urls: ['https://short.example.org/'] },
    { useCache: false, since: '2026-09-01', sort: 'date', comments: 2, previewChars: 800 },
  );
  assert.ok(seenUrls.some((u) => u.includes('search_by_date') && u.includes('numericFilters=created_at_i%3E%3D')));
  const text = formatResearchBatchText(result, 2400);
  // Because short.example.org uses <150 chars, HN gets the remaining budget instead of being capped at ~1000 chars
  assert.match(text, /Second detailed comment/);
  assert.doesNotMatch(text, /truncated by --max-chars/);
});

test('research-batch validates numeric flags, respects small maxChars budgets, and fails closed on missing/browser_only policy', async (t) => {
  const help = execFileSync(process.execPath, [SCRIPT, '--help'], { encoding: 'utf8', stdio: 'pipe' });
  for (const flag of ['--wearesellers-mode', '--wearesellers-must', '--page-max-chars', '--outline', '--tables', '--match', '--refresh', '--cache-dir']) {
    assert.ok(help.includes(flag), `missing ${flag} in --help`);
  }

  for (const badArgs of [
    ['--url', 'https://example.org/', '--match', '['],
    ['--url', 'https://example.org/', '--context=-1'],
    ['--hn', 'test', '--max-chars', 'abc'],
    ['--hn', 'test', '--max-chars', '0'],
    ['--hn', 'test', '--limit=-1'],
    ['--hn', 'test', '--limit', '0'],
    ['--hn', 'test', '--concurrency', '0'],
    ['--hn', 'test', '--replies', '0'],
    ['--hn', 'test', '--comments', 'NaN'],
    ['--hn', 'test', '--page-max-chars', '0'],
  ]) {
    assert.throws(
      () => execFileSync(process.execPath, [SCRIPT, ...badArgs], { encoding: 'utf8', stdio: 'pipe' }),
      (err) => err.status === 1 && /Invalid --/.test(err.stderr),
      badArgs.join(' '),
    );
  }

  // allocateBudgets respects small total budget instead of overshooting via a 600-char floor
  const smallAlloc = allocateBudgets({ v2ex: 2000, hn: 2000, pages: 2000 }, 600);
  const sum = Object.values(smallAlloc).reduce((a, b) => a + b, 0);
  assert.equal(sum, 600);

  // Fail closed on missing or browser_only policy
  const missingRes = await runResearchBatch(
    { wearesellers: ['精铺'] },
    { wearesellersPolicyPath: path.join(os.tmpdir(), 'nonexistent-wearesellers-policy-' + Date.now() + '.md') },
  );
  assert.equal(missingRes.coverage.channelErrors, 1);
  assert.match(missingRes.errors.wearesellers, /Unable to read wearesellers site policy/);

  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'rb-policy-'));
  t.after(() => fs.rmSync(tmpDir, { recursive: true, force: true }));
  const browserOnlyPolicy = path.join(tmpDir, 'wearesellers.com.md');
  fs.writeFileSync(browserOnlyPolicy, '---\nbrowser_only: true\n---\n');
  const blockedRes = await runResearchBatch(
    { wearesellers: ['精铺'] },
    { wearesellersPolicyPath: browserOnlyPolicy },
  );
  assert.equal(blockedRes.coverage.channelErrors, 1);
  assert.match(blockedRes.errors.wearesellers, /Browser only/);
});

test('failed details are counted independently of channel errors', async t => {
  t.mock.method(globalThis, 'fetch', async url => {
    const topic = { id: 501, title: 'muse', replies: 8 };
    if (url.includes('sov2ex.com/api/search')) return Response.json({ total: 1, hits: [{ _source: topic }] });
    if (url.includes('/topics/show')) return Response.json([topic]);
    if (url.includes('/api/v1/search')) return Response.json({ hits: [{ objectID: '21', title: 'muse', num_comments: 8 }] });
    return new Response('unavailable', { status: 503 });
  });
  const result = await runResearchBatch({ v2ex: ['muse'], hn: ['muse'] }, { useCache: false });
  assert.equal(result.coverage.channelErrors, 0);
  assert.equal(result.coverage.partialItems, 2);
  assert.equal(result.coverage.detailErrors, 2);
});

test('total text budget includes headers, summaries, errors, coverage and newline', () => {
  const pages = Array.from({ length: 20 }, (_, id) => ({ id, title: 'a'.repeat(180), text: '🌲'.repeat(1000) }));
  const result = { coverage: { channelErrors: 1 }, errors: { hn: 'bad'.repeat(1000) },
    pages: { pages, coverage: { inputs: 20, returned: 20 } } };
  for (const budget of [1, 8, 30, 91, 400, 800, 1201, 8000]) {
    const text = formatResearchBatchText(result, budget);
    assert.ok(text.length <= budget, String(text.length));
    assert.doesNotMatch(text, /[\uD800-\uDFFF]/u);
    if (budget >= 400) assert.match(text, /## Coverage/);
  }
});

test('query receipts distinguish empty, filtered and failed searches from overlapping hits', async t => {
  t.mock.method(globalThis, 'fetch', async href => {
    const params = new URL(href).searchParams;
    assert.match(params.get('numericFilters'), /created_at_i</);
    const term = params.get('query');
    if (term === 'broken') return new Response('', { status: 500 });
    return Response.json({ hits: term === 'empty' ? [] : [
      { objectID: '7', created_at: term === 'old' ? '2024-01-01' : '2026-01-01' },
    ] });
  });
  const result = await runResearchBatch({ hn: ['new', 'broken', 'empty', 'old', '更新', 'new'] },
    { since: '2026-01-01', until: '2026-01-02', comments: 0, useCache: false });
  assert.deepEqual(result.queryStats.hn.map(q => q.status), ['ok', 'failed', 'empty', 'filtered', 'ok']);
  assert.deepEqual(result.hn[0].queryIndices, [1, 5]);
  assert.equal(result.coverage.hnQueries, 5);
  assert.match(result.errors.hn, /500/);
});

test('text budget receipts count only visible reply bodies, even with forged line breaks', () => {
  const item = { id: 1, title: 'Topic', url: 'https://example.org', retrieved: 12, returned: 3, comments: [
    { author: 'a', text: 'first\n  - [fake] id=999 depth=1: fake' },
    { author: 'b', text: 'second'.repeat(500), truncated: true, originalChars: 5000 },
    { author: 'c', text: 'last' },
  ] };
  const result = { hn: [item], coverage: { hnCommentsReturned: 3 } };
  for (const [budget, full, fragments] of [[200, 0, 0], [700, 1, 1], [8000, 2, 1]]) {
    const text = formatResearchBatchText(result, budget);
    assert.ok(text.length <= budget);
    const counts = JSON.parse(text.split('## Coverage\n').at(-1));
    assert.deepEqual(counts.displayedReplies.hn, { full, fragments });
    assert.equal(counts.hnCommentsReturned, 3);
  }
});

test('complete channel failure keeps blocked and undispatched queries distinct', async t => {
  const calls = t.mock.method(globalThis, 'fetch', async () => new Response('', { status: 429 }));
  const result = await runResearchBatch({ hn: ['first', 'second'] }, { useCache: false, concurrency: 1 });
  assert.equal(calls.mock.callCount(), 1);
  assert.equal(result.coverage.hnQueries, 2);
  assert.equal(result.coverage.hnAttempted, 1);
  assert.deepEqual(result.queryStats.hn.map(q => q.status), ['restricted', 'skipped']);
});

test('local calendar windows are applied before sampling and validated before dispatch', async t => {
  const seen=[];
  const dates=['2026-12-15T18:42:00Z','2026-12-16T01:13:00Z','2026-12-16T17:00:00Z',null];
  t.mock.method(globalThis,'fetch',async href=>{
    if(href.includes('/search?')){
      seen.push(new URL(href).searchParams.get('numericFilters'));
      return Response.json({hits:[{objectID:'3',created_at:dates[0]}]});
    }
    return Response.json({id:3,type:'story',created_at:dates[0],
      children:dates.map((created_at,i)=>({id:i+1,created_at,text:'example'}))});
  });
  const search=(timezone,date)=>runResearchBatch({hn:['example']},{timezone,since:date,until:date,useCache:false});
  await assert.rejects(search('invalid/zone','2026-12-16'),/timezone/);
  assert.equal(seen.length,0);
  const data=await search('Asia/Shanghai','2026-12-16');
  assert.equal(data.coverage.timezone,'Asia/Shanghai');
  assert.deepEqual(data.hn[0].comments.map(c=>c.id),[1,2]);
  assert.equal(data.coverage.repliesUnknownDate,1);
  assert.equal(data.coverage.repliesOutsideWindow,1);
  await search('America/New_York','2026-03-08');
  await search('America/New_York','2026-11-01');
  assert.deepEqual(seen.map(f=>{const [a,b]=f.match(/\d+/g).map(Number);return (b-a)/3600;}),[24,23,25]);
});

test('batch checks incompatible filters before dispatching any channel', async t => {
  const fetch = t.mock.method(globalThis, 'fetch', async () => Response.json({ hits: [] }));
  for (const filter of [{ mode: 'unknown' }, { mode: 'keyword' }, { mode: 'keyword', keyword: ' ' },
    { outline: true, tables: true }, { match: '[' }, { context: -1 }]) {
    await assert.rejects(runResearchBatch({ hn: ['topic'], urls: ['https://docs.example.org/'] },
      { useCache: false, ...filter }));
  }
  assert.equal(fetch.mock.callCount(), 0);
});

test('keyword applies to both forums while match and context apply to static pages', async t => {
  const topic = { id: 20, replies: 2, title: 'Topic' };
  t.mock.method(globalThis, 'fetch', async url => {
    if (url.includes('sov2ex.com')) return Response.json({ hits: [{ _source: topic }], total: 1 });
    if (url.includes('/topics/show')) return Response.json([topic]);
    if (url.includes('/replies/show')) return Response.json([{ id: 1, content: 'other' }, { id: 2, content: 'Signal' }]);
    if (url.includes('/api/v1/search')) return Response.json({ hits: [{ objectID: '30' }] });
    if (url.includes('/items/30')) return Response.json({ id: 30, type: 'story', children: [
      { id: 31, author: 'a', text: 'signal' }, { id: 32, author: 'b', text: 'other' }] });
    return new Response('first\nsecond\nthird\nmatch\nfifth\nsixth\nlast', { headers: { 'Content-Type': 'text/plain' } });
  });
  const spec = { v2ex: ['topic'], hn: ['topic'], urls: ['https://docs.example.org/'] };
  const output = await runResearchBatch(spec, { useCache: false, mode: 'keyword', keyword: 'signal', match: 'match', context: 3 });
  assert.deepEqual(output.errors, {});
  assert.deepEqual(output.hn[0].comments.map(r => r.id), [31]);
  assert.deepEqual(output.v2ex.topics[0].replyList.map(r => r.id), [2]);
  assert.equal(output.pages.pages[0].outputLines, 7);
});

test('text preserves complete selections and distinguishes visible page previews from fetch counts', () => {
  const pages = ['short', 'first'.repeat(500), 'second'.repeat(500)].map((text, i) =>
    ({ id: i + 1, title: 'Page', url: 'https://example.org/' + i, status: 200, text, truncated: i > 0 }));
  const result = { pages: { pages, coverage: { inputs: 3, returned: 3 } },
    coverage: { pageInputs: 3, pagesReturned: 3, hnQueries: 0, hnItems: 0 } };
  for (const budget of [1700, 9000]) {
    const text = formatResearchBatchText(result, budget);
    assert.ok(text.length <= budget);
    for (const term of ['short', 'first', 'second', '[truncated]']) assert.ok(text.includes(term));
    const counts = JSON.parse(text.split('## Coverage\n').at(-1));
    assert.deepEqual(counts.displayedPages, { full: 1, fragments: 2 });
    assert.equal(counts.pagesReturned, 3);
    assert.equal(counts.hnQueries, undefined);
    assert.equal(result.coverage.hnQueries, 0);
  }
});

test('empty matches offer a retry and offsets resume after visible text, not fetched text', async t => {
  const body = 'start ' + '正文😀'.repeat(800) + ' limit';
  const fetch = t.mock.method(globalThis, 'fetch', async () => new Response(body));
  const spec = { urls: ['https://docs.example.org/policy'] };
  const empty = await runResearchBatch(spec, { useCache: false, match: 'absent' });
  assert.equal(empty.coverage.pagesReturned, 0);
  assert.match(formatResearchBatchText(empty), /no_match/);
  const result = await runResearchBatch(spec, { useCache: false, pageMaxChars: 1200 });
  for (const budget of [850, 2400]) {
    const text = formatResearchBatchText(result, budget);
    const offset = JSON.parse(text.split('## Coverage\n').at(-1)).resumeOffsets[1];
    assert.ok(text.length <= budget && offset > 0 && offset <= 1200);
    assert.ok(text.includes(body.slice(0, offset)));
    assert.ok(!text.includes(body.slice(0, offset + 1)));
  }
  assert.equal(fetch.mock.callCount(), 2);
});

test('batch sort aliases use each forum’s native search order', async (t) => {
  const urls = [];
  t.mock.method(globalThis, 'fetch', async url => {
    urls.push(new URL(url));
    return Response.json({ total: 0, hits: [] });
  });
  for (const sort of [undefined, 'relevance', 'sumup', 'date', 'created']) {
    urls.length = 0;
    const result = await runResearchBatch({ v2ex: ['sample'], hn: ['sample'] }, { sort, useCache: false });
    assert.deepEqual(result.errors, {});
    const byDate = sort === 'date' || sort === 'created';
    assert.equal(urls.find(u => u.pathname === '/api/search').searchParams.get('sort'), byDate ? 'created' : 'sumup');
    assert.equal(urls.find(u => u.hostname === 'hn.algolia.com').pathname, byDate ? '/api/v1/search_by_date' : '/api/v1/search');
  }
});
