import test from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import { once } from 'node:events';
import { validateFetchUrl, safeFetch, fetchCleanPage } from './fetch-clean.mjs';
import fs from 'node:fs/promises';
import path from 'node:path';
import os from 'node:os';

test('policy applies before fetching and on redirects', async (t) => {
  let calls = 0;
  t.mock.method(globalThis, 'fetch', async () => {
    calls++;
    return Response.redirect('https://linux.do/t/1');
  });
  for (const host of ['wearesellers.com', 'a.wearesellers.com.', 'linux.do', 'www.reddit.com/a%2Ejson/']) {
    assert.throws(() => validateFetchUrl('https://' + host), { code: 'SITE_POLICY' });
  }
  await assert.rejects(safeFetch('https://example.org'), { code: 'SITE_POLICY' });
  assert.equal(calls, 1);
});

test('timeout includes stalled body after headers', async (t) => {
  const server = http.createServer((req, res) => res.write('start'));
  server.listen(0, '127.0.0.1');
  await once(server, 'listening');
  t.after(() => {
    server.closeAllConnections();
    server.close();
  });
  await assert.rejects(
    safeFetch('http://127.0.0.1:' + server.address().port, { timeoutMs: 100, allowPrivate: true }),
    /timeout|abort/i,
  );
});

test('binary and streamed size limits, GBK, no retry on throttling', async (t) => {
  const url = 'https://example.org';
  const samples = [
    new Response('abc'),
    new Response('', { headers: { 'content-type': 'image/jpeg' } }),
    new Response(Uint8Array.from([0xd6, 0xd0]), { headers: { 'content-type': 'text/html;charset=gbk' } }),
    new Response('', { status: 429 }),
  ];
  t.mock.method(globalThis, 'fetch', async () => samples.shift());
  await assert.rejects(safeFetch(url, { maxBytes: 2 }), /limit/);
  await assert.rejects(safeFetch(url), /binary/);
  assert.equal((await safeFetch(url)).body, '中');
  assert.equal((await safeFetch(url)).status, 429);
});

test('refresh replaces public entry and invalidates newly private entry', async (t) => {
  const cacheDir = await fs.mkdtemp(path.join(os.tmpdir(), 'refresh-'));
  t.after(() => fs.rm(cacheDir, { recursive: true, force: true }));
  let count = 0;
  t.mock.method(
    globalThis,
    'fetch',
    async () =>
      new Response(String(++count), {
        headers: count === 3 ? { 'Cache-Control': 'private' } : {},
      }),
  );
  const read = (refresh) => fetchCleanPage('https://example.org', { cacheDir, refresh });
  assert.equal((await read()).text, '1');
  assert.equal((await read(true)).text, '2');
  assert.equal((await read()).text, '2');
  assert.equal((await read(true)).cacheFile, null);
  assert.equal((await read()).text, '4');
});

test('explicit navigation guards operate without any request', async () => {
  const { blockedNavigation } = await import('./url-safety.mjs');
  assert.equal(blockedNavigation('about:blank'), false);
  assert.equal(blockedNavigation('https://sub.xhslink.com./'), true);
  assert.equal(blockedNavigation('https://r.jina.ai/https://www.xiaohongshu.com/'), true);
  assert.throws(() => validateFetchUrl('https://r.jina.ai/https://linux.do/'), { code: 'SITE_POLICY' });
});

test('decodeBytes falls back to utf-8 on unsupported or malformed charset labels', async () => {
  const { decodeBytes } = await import('./lib/http-client.mjs');
  const bytes = Buffer.from('<meta charset="bogus-enc-999"><p>你好世界</p>', 'utf8');
  assert.match(decodeBytes(bytes, 'text/html; charset=bogus-charset-xyz'), /你好世界/);
  assert.match(decodeBytes(bytes, 'text/html'), /你好世界/);
});

test('concurrent same-key cache replacements always publish complete records', async t => {
  const { Worker } = await import('node:worker_threads');
  const { writeCache } = await import('./lib/cache.mjs');
  const dir = await fs.mkdtemp(path.join(os.tmpdir(), 'cache-race-'));
  t.after(() => fs.rm(dir, { force: true, recursive: true }));
  const file = path.join(dir, 'entry.json');
  const url = 'https://example.org/cache';
  assert.ok(writeCache(file, { url }, 60000));
  const code = [
    'import { writeCache, readCache } from ' + JSON.stringify(new URL('./lib/cache.mjs', import.meta.url).href),
    'import { workerData } from "node:worker_threads"',
    'const {file, url} = workerData',
    'for (let i = 0; i < 75; i++) {',
    '  if (!writeCache(file, {url, i}, 60000)) throw Error("write failed")',
    '  if (!readCache(file, 60000)) throw Error("reader missed published record")',
    '}',
  ].join('\n');
  const results = await Promise.allSettled(Array.from({length: 4}, () =>
    once(new Worker(new URL('data:text/javascript,' + encodeURIComponent(code)), { workerData: { file, url } }), 'exit')));
  for (const result of results) assert.deepEqual(result.value, [0], result.reason?.message);
  assert.deepEqual(await fs.readdir(dir), ['entry.json']);
});

test('writeCache and readCache retry transient sharing errors only on win32', async (t) => {
  const syncFs = (await import('node:fs')).default;
  const { writeCache, readCache } = await import('./lib/cache.mjs');
  const dir = await fs.mkdtemp(path.join(os.tmpdir(), 'cache-win-retry-'));
  t.after(() => fs.rm(dir, { force: true, recursive: true }));
  const file = path.join(dir, 'entry.json');
  const url = 'https://example.org/win-retry';

  const originalPlatform = Object.getOwnPropertyDescriptor(process, 'platform');
  t.after(() => Object.defineProperty(process, 'platform', originalPlatform));
  const setPlatform = (value) =>
    Object.defineProperty(process, 'platform', { ...originalPlatform, value });
  const transient = (code) => Object.assign(new Error(`simulated ${code}`), { code });

  const realRename = syncFs.renameSync;
  const realRead = syncFs.readFileSync;
  let renameAttempts = 0;
  let readAttempts = 0;
  t.mock.method(syncFs, 'renameSync', (src, dst) => {
    renameAttempts++;
    if (renameAttempts <= 2) throw transient(renameAttempts === 1 ? 'EPERM' : 'EBUSY');
    return realRename(src, dst);
  });
  t.mock.method(syncFs, 'readFileSync', (target, enc) => {
    if (target === file && ++readAttempts === 1) throw transient('EACCES');
    return realRead(target, enc);
  });

  setPlatform('win32');
  assert.equal(writeCache(file, { url, v: 1 }, 60000), true);
  assert.equal(renameAttempts, 3);
  assert.equal(readCache(file, 60000)?.v, 1);
  assert.equal(readAttempts, 2);
  assert.deepEqual(await fs.readdir(dir), ['entry.json']);

  renameAttempts = 0;
  setPlatform('darwin');
  assert.equal(writeCache(file, { url, v: 2 }, 60000), false);
  assert.equal(renameAttempts, 1);
  assert.deepEqual(await fs.readdir(dir), ['entry.json']);

  setPlatform('win32');
  t.mock.restoreAll();
  let persistentAttempts = 0;
  t.mock.method(syncFs, 'renameSync', () => {
    persistentAttempts++;
    throw transient('EPERM');
  });
  assert.equal(writeCache(file, { url, v: 3 }, 60000), false);
  assert.equal(persistentAttempts, 12);
  assert.deepEqual(await fs.readdir(dir), ['entry.json']);
});
