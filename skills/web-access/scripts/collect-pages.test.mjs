import test from 'node:test';
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { collectPages, parseUrlInput } from './collect-pages.mjs';

const COLLECT_SCRIPT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), 'collect-pages.mjs');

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

test('parseUrlInput handles JSON arrays and newline lists, and CLI accepts positional URLs', () => {
  assert.deepEqual(parseUrlInput('\uFEFF["https://a.example/","https://b.example/"]'), [
    'https://a.example/',
    'https://b.example/',
  ]);
  assert.deepEqual(parseUrlInput('# comment\nhttps://a.example/\n\nhttps://b.example/\n'), [
    'https://a.example/',
    'https://b.example/',
  ]);
  const help = execFileSync(process.execPath, [COLLECT_SCRIPT, '--help'], { encoding: 'utf8', stdio: 'pipe' });
  assert.match(help, /\[url1 url2 \.\.\.\]/);
  assert.match(help, /--stdin/);
});

test('collectPages fans out redirect broker URLs concurrently instead of serializing on broker host', async (t) => {
  let active = 0,
    max = 0;
  t.mock.method(globalThis, 'fetch', async () => {
    max = Math.max(++active, max);
    await new Promise((r) => setTimeout(r, 20));
    active--;
    return new Response('<title>Target</title><main><p>Content ok</p></main>', {
      headers: { 'Content-Type': 'text/html; charset=utf-8' },
    });
  });
  const { coverage } = await collectPages(
    [
      'https://vertexaisearch.cloud.google.com/grounding-api-redirect/aaa',
      'https://vertexaisearch.cloud.google.com/grounding-api-redirect/bbb',
    ],
    { concurrency: 2, useCache: false },
  );
  assert.equal(max, 2);
  assert.equal(coverage.successful, 2);
});
