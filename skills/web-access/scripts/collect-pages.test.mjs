import test from 'node:test';
import assert from 'node:assert/strict';
import { collectPages } from './collect-pages.mjs';

test('batch preserves input order, limits concurrency and compares entire pages', async (t) => {
  const main = Array.from({ length: 300 }, (_, i) => 'test' + i + '示例').join(' ');
  let busy = 0,
    max = 0;
  const hosts = new Set();
  t.mock.method(globalThis, 'fetch', async (url) => {
    const host = new URL(url).hostname;
    assert.ok(!hosts.has(host));
    hosts.add(host);
    max = Math.max(++busy, max);
    await new Promise((r) => setTimeout(r, 5));
    busy--;
    hosts.delete(host);
    if (url.endsWith('stop')) return new Response('slow', { status: 429 });
    return new Response(main + (url.endsWith('edit') ? 'revision' : ''));
  });
  const urls = [
    'a.example.org/a',
    'b.example.org/a',
    'a.example.org/a#x',
    'a.example.org/edit',
    'linux.do/t/1',
    'c.example.org/stop',
    'c.example.org/skip',
    'a.example.org/?token=fake',
  ];
  const { pages, coverage } = await collectPages(
    urls.map((u) => 'https://' + u),
    { concurrency: 2, useCache: false, maxChars: 10 },
  );
  assert.equal(max, 2);
  assert.equal(pages[1].sameContentAs, 1);
  assert.equal(pages[2].sameUrlAs, 1);
  assert.equal(pages[3].similarTo, 1);
  assert.equal(pages[4].error, 'SITE_POLICY');
  assert.match(pages[6].error, /Skipped/);
  assert.doesNotMatch(JSON.stringify(pages), /fake/);
  assert.equal(coverage.returned, 2);
  assert.equal(coverage.failedOrSkipped, 4);
});
