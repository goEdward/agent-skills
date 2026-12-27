import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { extractDocument, fetchCleanPage } from './fetch-clean.mjs';
import { selectPage } from './lib/select.mjs';
const html = fs.readFileSync(new URL('fixtures/reading.html', import.meta.url), 'utf8');
const doc = extractDocument(html, 'text/html', 'https://example.org');
test('retain duplicate cells, links, indentation, remove navigation and private URL values', () => {
  const { text } = selectPage(doc);
  assert.match(text, /\| 99 \| 99 \|/);
  assert.ok(text.includes('if x:\n    print(x)'));
  assert.ok(text.includes('[来源](https://example.org/ref)'));
  assert.doesNotMatch(text, /首页|其他|fake/);
  assert.ok(extractDocument(html, 'text/html', undefined, { whole: true }).lines.includes('其他'));
});
test('outline, hierarchical sections, tables, continuation', () => {
  assert.equal(selectPage(doc, { outline: true }).outputLines, 3);
  assert.equal(selectPage(doc, { section: 1 }).text, selectPage(doc).text);
  assert.doesNotMatch(selectPage(doc, { section: 2 }).text, /print/);
  assert.equal(selectPage(doc, { tables: true, section: 3 }).text, '');
  const a = selectPage(doc, { maxChars: 12 });
  assert.equal(a.text + selectPage(doc, { offset: a.nextOffset }).text, selectPage(doc).text);
});
test('match excludes context and failures are explicit', async (t) => {
  const cases = [
    new Response('a\nb\n命中\nc\nd\ne\nf\n命中\ng'),
    new Response('Please enable JavaScript'),
    new Response('error', { status: 404 }),
  ];
  t.mock.method(globalThis, 'fetch', async () => cases.shift());
  const read = () => fetchCleanPage('https://example.org', { match: '命中', useCache: false });
  const page = await read();
  assert.equal(page.matchedLines, 2);
  assert.equal(page.outputLines, 7);
  assert.equal((await read()).issue, 'possible_access_wall');
  assert.equal((await read()).issue, 'HTTP 404');
});

test('honor document base, ignore hidden article and avoid broken Unicode continuations', () => {
  const doc = extractDocument(
    '<base href="/sub/"><div hidden><article>hidden</article></div><p>甲😀乙</p><a href="a">链接</a>',
    'text/html',
    'https://example.org',
  );
  const page = selectPage(doc, { maxChars: 2 });
  assert.equal(page.text, '甲');
  assert.equal(selectPage(doc, { offset: page.nextOffset }).text, '😀乙\n[链接](https://example.org/sub/a)');
});

test('Chinese Cloudflare challenge pages are detected as possible_access_wall and not cached', async (t) => {
  const cases = [
    new Response('<html><head><title>请稍候…</title></head><body><p>正在验证您是否是真人</p></body></html>', {
      headers: { 'Content-Type': 'text/html; charset=utf-8' },
    }),
    new Response('<html><head><title>Check</title></head><body><p>正在验证您是否是真人，这可能需要几秒钟</p></body></html>', {
      headers: { 'Content-Type': 'text/html; charset=utf-8' },
    }),
  ];
  t.mock.method(globalThis, 'fetch', async () => cases.shift());
  const first = await fetchCleanPage('https://cf-title.example.org', { useCache: false });
  const second = await fetchCleanPage('https://cf-body.example.org', { useCache: false });
  assert.equal(first.issue, 'possible_access_wall');
  assert.equal(second.issue, 'possible_access_wall');
});

test('a title-only shell is distinct from a login wall or a short factual answer', async () => {
  const { pageIssue } = await import('./lib/extract.mjs');
  const check = lines => pageIssue(200, { title: 'Product', lines });
  assert.equal(check(['# Product', 'Loading...']), 'possible_shell');
  assert.equal(check(['# Product']), 'possible_shell');
  assert.equal(check(['请先登录']), 'possible_access_wall');
  assert.equal(check(['# Product', 'Free']), null);
});

test('soft 404s are flagged without rejecting articles about missing pages', async (t) => {
  const pages = [
    '<title>Page Not Found</title><h1>Page Not Found</h1><p>This page might have moved or been deleted.</p>',
    '<title>404 Not Found - HTTP</title><h1>404 Not Found</h1><p>This status indicates a missing resource.</p>',
    '<title>Custom 404 pages</title><h1>Page Not Found</h1><p>Use this heading in your template.</p>',
    '<title>Page Not Found</title><h1>Designing an error page</h1><p>Use a clear title.</p>',
  ];
  t.mock.method(globalThis, 'fetch', async () => new Response(pages.shift(), { headers: { 'Content-Type': 'text/html' } }));
  for (const expected of ['possible_not_found', null, null, null]) {
    const page = await fetchCleanPage('https://example.org/docs', { useCache: false });
    assert.equal(page.issue, expected);
  }
});
