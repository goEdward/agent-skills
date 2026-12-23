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

test('refresh retries transient win32 unlink errors and fences persistent unlink failures on private responses', async (t) => {
  const syncFs = (await import('node:fs')).default;
  const { cachePathFor, readCache } = await import('./lib/cache.mjs');
  const cacheDir = await fs.mkdtemp(path.join(os.tmpdir(), 'cache-win-unlink-'));
  t.after(() => fs.rm(cacheDir, { recursive: true, force: true }));
  const url = 'https://example.org/win-unlink';
  const cacheFile = cachePathFor(url, cacheDir);

  const originalPlatform = Object.getOwnPropertyDescriptor(process, 'platform');
  t.after(() => Object.defineProperty(process, 'platform', originalPlatform));
  const setPlatform = (value) =>
    Object.defineProperty(process, 'platform', { ...originalPlatform, value });
  const transient = (code) => Object.assign(new Error(`simulated ${code}`), { code });
  const realUnlink = syncFs.unlinkSync;
  const realRename = syncFs.renameSync;

  // 1) Transient EBUSY on win32: retry succeeds, private response does not resurrect public-old
  setPlatform('win32');
  let seq = 0;
  t.mock.method(globalThis, 'fetch', async () => {
    seq++;
    if (seq === 1) return new Response('public-old');
    if (seq === 2) return new Response('private-new', { headers: { 'Cache-Control': 'private' } });
    return new Response('fresh-public');
  });
  let unlinkAttempts = 0;
  t.mock.method(syncFs, 'unlinkSync', (target) => {
    if (target === cacheFile && ++unlinkAttempts === 1) throw transient('EBUSY');
    return realUnlink(target);
  });

  assert.equal((await fetchCleanPage(url, { cacheDir })).text, 'public-old');
  const refreshed = await fetchCleanPage(url, { cacheDir, refresh: true });
  assert.equal(refreshed.text, 'private-new');
  assert.equal(refreshed.cacheFile, null);
  assert.deepEqual(refreshed.warnings, []);
  assert.equal(unlinkAttempts, 2);
  const afterTransient = await fetchCleanPage(url, { cacheDir });
  assert.equal(afterTransient.fromCache, false);
  assert.equal(afterTransient.text, 'fresh-public');
  assert.equal(seq, 3);

  // 2) Persistent unlink EBUSY (rename still works -> tombstone replaces stale content + explicit warning)
  t.mock.restoreAll();
  seq = 0;
  t.mock.method(globalThis, 'fetch', async () => {
    seq++;
    if (seq === 1) return new Response('public-old-2');
    if (seq === 2) return new Response('private-new-2', { headers: { 'Cache-Control': 'private' } });
    return new Response('fresh-public-2');
  });
  const first2 = await fetchCleanPage(url, { cacheDir, refresh: true });
  assert.equal(first2.text, 'public-old-2');
  unlinkAttempts = 0;
  t.mock.method(syncFs, 'unlinkSync', (target) => {
    if (target === cacheFile) {
      unlinkAttempts++;
      throw transient('EBUSY');
    }
    return realUnlink(target);
  });
  const priv2 = await fetchCleanPage(url, { cacheDir, refresh: true });
  assert.equal(priv2.text, 'private-new-2');
  assert.equal(priv2.cacheFile, null);
  assert.equal(unlinkAttempts, 12);
  assert.ok(priv2.warnings.includes('cache_invalidation_failed'));
  assert.equal(readCache(cacheFile, 60000), null);
  const rawTombstone = JSON.parse(await fs.readFile(cacheFile, 'utf8'));
  assert.equal(rawTombstone.invalidated, true);
  assert.equal(rawTombstone.expiresAt, 0);
  const afterTombstone = await fetchCleanPage(url, { cacheDir });
  assert.equal(afterTombstone.fromCache, false);
  assert.equal(afterTombstone.text, 'fresh-public-2');

  // 3) Persistent unlink + rename EBUSY -> stale file fenced on disk/memory, never resurrected, recovers on next write
  t.mock.restoreAll();
  seq = 0;
  t.mock.method(globalThis, 'fetch', async () => {
    seq++;
    if (seq === 1) return new Response('public-old-3');
    if (seq === 2) return new Response('private-new-3', { headers: { 'Cache-Control': 'private' } });
    return new Response('fresh-public-3');
  });
  assert.equal((await fetchCleanPage(url, { cacheDir, refresh: true })).text, 'public-old-3');
  let blocked = true;
  t.mock.method(syncFs, 'unlinkSync', (target) => {
    if (blocked && target === cacheFile) throw transient('EBUSY');
    return realUnlink(target);
  });
  t.mock.method(syncFs, 'renameSync', (src, dst) => {
    if (blocked && dst === cacheFile) throw transient('EBUSY');
    return realRename(src, dst);
  });
  const priv3 = await fetchCleanPage(url, { cacheDir, refresh: true });
  assert.equal(priv3.text, 'private-new-3');
  assert.equal(priv3.cacheFile, null);
  assert.ok(priv3.warnings.includes('cache_invalidation_failed'));
  // Even while the old file bytes remain on disk, normal readCache must refuse to trust public-old-3.
  assert.match(await fs.readFile(cacheFile, 'utf8'), /public-old-3/);
  assert.equal(readCache(cacheFile, 60000), null);
  blocked = false;
  const afterFence = await fetchCleanPage(url, { cacheDir });
  assert.equal(afterFence.fromCache, false);
  assert.equal(afterFence.text, 'fresh-public-3');
  const cachedAgain = await fetchCleanPage(url, { cacheDir });
  assert.equal(cachedAgain.fromCache, true);
  assert.equal(cachedAgain.text, 'fresh-public-3');
});

test('writeCache retries transient win32 temp writes with fresh paths, cleans partial files, and never breaks fetch', async (t) => {
  const syncFs = (await import('node:fs')).default;
  const { writeCache, readCache } = await import('./lib/cache.mjs');
  const dir = await fs.mkdtemp(path.join(os.tmpdir(), 'cache-win-temp-'));
  t.after(() => fs.rm(dir, { recursive: true, force: true }));
  const file = path.join(dir, 'entry.json');
  const url = 'https://example.org/win-temp';

  const originalPlatform = Object.getOwnPropertyDescriptor(process, 'platform');
  t.after(() => Object.defineProperty(process, 'platform', originalPlatform));
  const setPlatform = (value) =>
    Object.defineProperty(process, 'platform', { ...originalPlatform, value });
  const transient = (code) => Object.assign(new Error(`simulated ${code}`), { code });
  const realWrite = syncFs.writeFileSync;

  // Simulate partial write on attempt 1 + EACCES: must clean temp1 and retry with a distinct temp2
  setPlatform('win32');
  const seenTemps = [];
  t.mock.method(syncFs, 'writeFileSync', (target, data, opts) => {
    if (String(target).endsWith('.tmp')) {
      seenTemps.push(String(target));
      if (seenTemps.length === 1) {
        realWrite(target, '{"partial":', opts);
        throw transient('EACCES');
      }
    }
    return realWrite(target, data, opts);
  });
  assert.equal(writeCache(file, { url, v: 1 }, 60000), true);
  assert.equal(seenTemps.length, 2);
  assert.notEqual(seenTemps[0], seenTemps[1]);
  assert.equal(readCache(file, 60000)?.v, 1);
  assert.deepEqual(await fs.readdir(dir), ['entry.json']);

  // Non-win32 must not retry temp write EACCES
  setPlatform('darwin');
  seenTemps.length = 0;
  t.mock.restoreAll();
  t.mock.method(syncFs, 'writeFileSync', (target, data, opts) => {
    if (String(target).endsWith('.tmp')) {
      seenTemps.push(String(target));
      realWrite(target, '{"partial":', opts);
      throw transient('EACCES');
    }
    return realWrite(target, data, opts);
  });
  assert.equal(writeCache(file, { url, v: 2 }, 60000), false);
  assert.equal(seenTemps.length, 1);
  assert.deepEqual(await fs.readdir(dir), ['entry.json']);

  // Persistent temp write failure on win32 retries 12x with fresh paths, returns false, and fetchCleanPage still succeeds
  setPlatform('win32');
  seenTemps.length = 0;
  t.mock.restoreAll();
  t.mock.method(syncFs, 'writeFileSync', (target, data, opts) => {
    if (String(target).endsWith('.tmp')) {
      seenTemps.push(String(target));
      throw transient('EACCES');
    }
    return realWrite(target, data, opts);
  });
  t.mock.method(globalThis, 'fetch', async () => new Response('fetched-ok'));
  const page = await fetchCleanPage('https://example.org/temp-fail', { cacheDir: dir });
  assert.equal(page.text, 'fetched-ok');
  assert.equal(page.cacheFile, null);
  assert.equal(seenTemps.length, 12);
  assert.equal(new Set(seenTemps).size, 12);
  assert.deepEqual(await fs.readdir(dir), ['entry.json']);
});

test('expired readCache and prepareCache never delete a concurrently published newer cache record', async (t) => {
  const syncFs = (await import('node:fs')).default;
  const { cachePathFor, prepareCache, readCache, writeCache } = await import('./lib/cache.mjs');
  const dir = await fs.mkdtemp(path.join(os.tmpdir(), 'cache-race-evict-'));
  t.after(() => fs.rm(dir, { recursive: true, force: true }));
  const url = 'https://example.org/evict-race';
  const file = cachePathFor(url, dir);

  // 1) Expired readCache interleaved with concurrent writeCache v2
  assert.equal(writeCache(file, { url, v: 1 }, 60000), true);
  const expiredData = JSON.parse(await fs.readFile(file, 'utf8'));
  expiredData.expiresAt = Date.now() - 1000;
  await fs.writeFile(file, JSON.stringify(expiredData), 'utf8');

  const realReadFile = syncFs.readFileSync;
  let injectedRead = false;
  let writeV2Ok = null;
  let injectReadError = null;
  t.mock.method(syncFs, 'readFileSync', (target, enc) => {
    const raw = realReadFile(target, enc);
    if (!injectedRead && target === file) {
      injectedRead = true;
      try {
        writeV2Ok = writeCache(file, { url, v: 2 }, 60000);
      } catch (err) {
        injectReadError = err;
      }
    }
    return raw;
  });
  assert.equal(readCache(file, 60000), null);
  t.mock.restoreAll();
  assert.equal(injectedRead, true);
  assert.ifError(injectReadError);
  assert.equal(writeV2Ok, true);
  assert.equal(readCache(file, 60000)?.v, 2);

  // 2) Expired prepareCache interleaved with concurrent writeCache v3
  // Inject after inspectCacheEntryForEviction closes its read fd (right before acquiring the key lock)
  // so Windows does not self-block renameSync against the same thread's still-open handle.
  const expiredData2 = JSON.parse(await fs.readFile(file, 'utf8'));
  expiredData2.expiresAt = Date.now() - 1000;
  await fs.writeFile(file, JSON.stringify(expiredData2), 'utf8');

  const realMkdirSync = syncFs.mkdirSync;
  const lockDir = file + '.lock';
  let injectedPrepare = false;
  let writeV3Ok = null;
  let injectPrepareError = null;
  t.mock.method(syncFs, 'mkdirSync', (target, opts) => {
    if (!injectedPrepare && target === lockDir) {
      injectedPrepare = true;
      try {
        writeV3Ok = writeCache(file, { url, v: 3 }, 60000);
      } catch (err) {
        injectPrepareError = err;
      }
    }
    return realMkdirSync(target, opts);
  });
  assert.equal(prepareCache(dir), true);
  t.mock.restoreAll();
  assert.equal(injectedPrepare, true);
  assert.ifError(injectPrepareError);
  assert.equal(writeV3Ok, true);
  assert.equal(readCache(file, 60000)?.v, 3);
});
