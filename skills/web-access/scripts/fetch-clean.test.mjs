import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import fs from 'node:fs/promises';
import http from 'node:http';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';
import {
  decodeHtmlEntities,
  extractCleanText,
  fetchCleanPage,
  fetchV2exTopic,
  filterLinesWithContext,
  isBlockedXiaohongshuHost,
  searchHackerNews,
  searchV2ex,
  validateFetchUrl,
} from './fetch-clean.mjs';

const SCRIPT_PATH = path.resolve(path.dirname(fileURLToPath(import.meta.url)), 'fetch-clean.mjs');

async function withMockServer(t, handler) {
  const server = http.createServer(handler);
  await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve));
  t.after(() => new Promise((resolve) => server.close(resolve)));
  const { port } = server.address();
  return `http://127.0.0.1:${port}`;
}

test('hard-blocks Xiaohongshu domains and private hosts by default', () => {
  for (const host of ['xiaohongshu.com', 'www.xiaohongshu.com', 'xhslink.com', 'a.xhslink.com']) {
    assert.equal(isBlockedXiaohongshuHost(host), true);
    assert.throws(() => validateFetchUrl(`https://${host}/explore/123`), { code: 'XHS_BLOCKED' });
  }
  assert.equal(isBlockedXiaohongshuHost('notxiaohongshu.com'), false);
  for (const url of ['http://127.0.0.1:8080/a', 'http://localhost/b', 'http://192.168.1.1/c']) {
    assert.throws(() => validateFetchUrl(url), { code: 'PRIVATE_HOST_BLOCKED' });
  }
  assert.equal(validateFetchUrl('https://example.com/page').hostname, 'example.com');
});

test('extractCleanText strips scripts/styles, decodes entities, and deduplicates consecutive lines', () => {
  const html = `<!doctype html><html><head><title>Vitals &amp; iStat</title><style>.a{color:red}</style></head>
  <body><script>window.x=1</script><svg><path/></svg>
  <h1>价格 &#x24;14.99</h1><p>价格 &#36;14.99</p><p>内存占用 &lt; 60 MB&nbsp;原生</p></body></html>`;
  const res = extractCleanText(html, 'text/html; charset=utf-8');
  assert.equal(res.title, 'Vitals & iStat');
  assert.deepEqual(res.lines, ['价格 $14.99', '内存占用 < 60 MB 原生']);
  assert.equal(decodeHtmlEntities('A&mdash;B&nbsp;C&#65;'), 'A—B CA');
});

test('filterLinesWithContext returns matching lines with context and separators', () => {
  const lines = ['line0', 'RAM 45MB', 'line2', 'gap1', 'gap2', 'gap3', 'CPU 1%', 'tail'];
  const out = filterLinesWithContext(lines, 'RAM|CPU', 1);
  assert.deepEqual(out, ['[1] line0', '[2] RAM 45MB', '[3] line2', '---', '[6] gap3', '[7] CPU 1%', '[8] tail']);
});

test('fetchCleanPage caches response on disk and supports --match without re-downloading', async (t) => {
  let hits = 0;
  const base = await withMockServer(t, (req, res) => {
    if (req.url === '/redirect-xhs') {
      res.writeHead(302, { Location: 'https://www.xiaohongshu.com/explore/abc' });
      res.end();
      return;
    }
    hits++;
    res.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8' });
    res.end('<html><head><title>Demo</title></head><body><p>Intro</p><p>Memory footprint 42MB</p><p>Footer</p></body></html>');
  });
  const cacheDir = await fs.mkdtemp(path.join(os.tmpdir(), 'fetch-clean-test-'));
  t.after(() => fs.rm(cacheDir, { recursive: true, force: true }));

  const sensitive = await fetchCleanPage(`${base}/page?api_key=secret123`, { allowPrivate: true, cacheDir });
  assert.ok(!sensitive.url.includes('secret123'));
  assert.equal(sensitive.cacheFile, null);
  assert.deepEqual(await fs.readdir(cacheDir), []);

  hits = 0;
  t.mock.method(globalThis, 'fetch', async url => {
    hits++;
    if (url.endsWith('/redirect-xhs')) return Response.redirect('https://www.xiaohongshu.com/');
    if (url.endsWith('/redirect')) return Response.redirect('https://example.org/?token=secret123');
    const headers = { 'Content-Type': 'text/html' };
    if (url.endsWith('/cookie')) headers['Set-Cookie'] = 'session=fake';
    if (url.endsWith('/stale')) headers['Cache-Control'] = 'max-age=0';
    if (url.endsWith('/private')) headers['Cache-Control'] = 'private, no-store';
    return new Response('<title>Demo</title><p>Memory footprint 42MB</p>', { headers });
  });
  const url = 'https://example.org/page';
  const first = await fetchCleanPage(url, { cacheDir });
  assert.equal(first.fromCache, false);
  assert.equal(first.title, 'Demo');
  const second = await fetchCleanPage(url, { cacheDir, match: 'Memory' });
  assert.equal(second.fromCache, true);
  assert.equal(hits, 1);
  assert.match(second.text, /Memory footprint 42MB/);
  await fs.utimes(first.cacheFile, 1, 1);
  const old = path.join(cacheDir, '0123456789abcdef0123.json');
  await fs.writeFile(old, JSON.stringify({url: 'https://example.org/?token=fake', status: 200, lines: [], fetchedAt: 'old'}));
  for (const suffix of ['private', 'redirect', 'cookie', 'stale', '?api_key=secret123']) {
    const page = await fetchCleanPage('https://example.org/' + suffix, { cacheDir });
    assert.equal(page.cacheFile, null);
  }
  assert.deepEqual(await fs.readdir(cacheDir), []);
  assert.equal((await fetchCleanPage(url, { cacheDir, useCache: false })).cacheFile, null);

  // Redirect into Xiaohongshu must still be blocked
  await assert.rejects(
    () => fetchCleanPage(`${base}/redirect-xhs`, { allowPrivate: true, cacheDir }),
    { code: 'XHS_BLOCKED' }
  );
});

test('searchV2ex, fetchV2exTopic, and searchHackerNews format canonical discussions cleanly', async (t) => {
  const base = await withMockServer(t, (req, res) => {
    res.writeHead(200, { 'Content-Type': 'application/json' });
    if (req.url.startsWith('/api/search?')) {
      res.end(
        JSON.stringify({
          total: 2,
          hits: [
            { _source: { id: 1001, title: '低回复贴', created: '2026-01-01T00:00:00', replies: 2, member: 'a', content: 'low' } },
            { _source: { id: 2002, title: '智能门锁推荐', created: '2026-05-01T00:00:00', replies: 30, member: 'b', content: 'OP正文' } },
          ],
        })
      );
      return;
    }
    if (req.url.startsWith('/api/topics/show.json')) {
      res.end(JSON.stringify([{ id: 2002, title: '智能门锁推荐', created: 1777593600, replies: 35, member: { username: 'b' }, content: '完整OP' }]));
      return;
    }
    if (req.url.startsWith('/api/replies/show.json')) {
      res.end(JSON.stringify([{ member: { username: 'u1' }, content: '干电池款最省心' }]));
      return;
    }
    if (req.url.startsWith('/api/v1/search?')) {
      res.end(JSON.stringify({ hits: [{ objectID: '49844804', title: 'Show HN: Vitals', points: 7, num_comments: 2, created_at: '2026-10-01T00:00:00Z', url: 'https://vitalsmac.com' }] }));
      return;
    }
    if (req.url === '/api/v1/items/49844804') {
      res.end(JSON.stringify({ id: 49844804, type: 'story', children: [{ author: 'dev1', text: '<p>Great&#x27;s app</p>' }] }));
      return;
    }
    res.statusCode = 404;
    res.end('{}');
  });

  const v2 = await searchV2ex('智能门锁', {
    minReplies: 10,
    repliesPerTopic: 5,
    allowPrivate: true,
    sov2exBase: base,
    v2exBase: base,
  });
  assert.equal(v2.topics.length, 1);
  assert.equal(v2.topics[0].url, 'https://www.v2ex.com/t/2002');
  assert.equal(v2.topics[0].replies, 35);
  assert.equal(v2.topics[0].replyList[0].content, '干电池款最省心');

  const single = await fetchV2exTopic('2002', { allowPrivate: true, v2exBase: base });
  assert.equal(single.id, 2002);

  const hn = await searchHackerNews('vitalsmac', { allowPrivate: true, hnBase: base });
  assert.equal(hn.length, 1);
  assert.equal(hn[0].url, 'https://news.ycombinator.com/item?id=49844804');
  assert.equal(hn[0].comments[0].text, "Great's app");
});

test('CLI exits with code 2 on blocked Xiaohongshu URL', () => {
  assert.throws(
    () => execFileSync(process.execPath, [SCRIPT_PATH, 'https://www.xiaohongshu.com/explore/1'], { encoding: 'utf8', stdio: 'pipe' }),
    (err) => err.status === 2 && /小红书/.test(err.stderr)
  );
});

test('CLI executes properly when invoked via a symlink (mounted skill view)', async (t) => {
  const tmpDir = await fs.mkdtemp(path.join(os.tmpdir(), 'fetch-clean-symlink-'));
  t.after(() => fs.rm(tmpDir, { recursive: true, force: true }));
  const linkPath = path.join(tmpDir, 'fetch-clean.mjs');
  try {
    await fs.symlink(SCRIPT_PATH, linkPath);
  } catch (err) {
    if (err && (err.code === 'EPERM' || err.code === 'EACCES')) {
      t.skip('symlink creation requires elevated privilege on this platform');
      return;
    }
    throw err;
  }
  const out = execFileSync(process.execPath, [linkPath, '--help'], { encoding: 'utf8', stdio: 'pipe' });
  assert.match(out, /fetch-clean\.mjs/);
  assert.throws(
    () => execFileSync(process.execPath, [linkPath, 'https://xhslink.com/abc'], { encoding: 'utf8', stdio: 'pipe' }),
    (err) => err.status === 2 && /小红书/.test(err.stderr)
  );
});

test('public page and topic cache hits do not extend the 2h and 30min deadlines', async t => {
  const cacheDir = await fs.mkdtemp(path.join(os.tmpdir(), 'cache-age-'));
  t.after(() => fs.rm(cacheDir, { recursive: true, force: true }));
  const start = Date.now();
  let minutes = 0;
  t.mock.method(Date, 'now', () => start + minutes * 60000);
  let topics = 0;
  t.mock.method(globalThis, 'fetch', async url => {
    if (url.includes('/topics/')) return Response.json([{ id: 12, title: String(++topics) }]);
    if (url.includes('/replies/')) return Response.json([]);
    return new Response('public page');
  });
  const page = () => fetchCleanPage('https://example.org/page', { cacheDir });
  const topic = () => fetchV2exTopic(12, { cacheDir });
  assert.equal((await page()).fromCache, false);
  await topic();
  minutes = 29;
  await topic();
  assert.equal(topics, 1);
  minutes = 30;
  await topic();
  assert.equal(topics, 2);
  minutes = 119;
  assert.equal((await page()).fromCache, true);
  minutes = 120;
  assert.equal((await page()).fromCache, false);
});

test('shorter origin lifetimes override local limits', async t => {
  const cacheDir = await fs.mkdtemp(path.join(os.tmpdir(), 'cache-origin-'));
  t.after(() => fs.rm(cacheDir, { recursive: true, force: true }));
  const start = Math.floor(Date.now() / 1000) * 1000;
  let now = start;
  t.mock.method(Date, 'now', () => now);
  t.mock.method(globalThis, 'fetch', async url => new Response('public page', {
    headers: url.endsWith('/age') ? { 'Cache-Control': 'max-age=90', Age: '30' }
      : { Expires: new Date(start + 60000).toUTCString() },
  }));
  for (const suffix of ['age', 'expires']) {
    const read = () => fetchCleanPage('https://example.org/' + suffix, { cacheDir });
    now = start;
    assert.equal((await read()).fromCache, false);
    now += 59000;
    assert.equal((await read()).fromCache, true);
    now += 1000;
    assert.equal((await read()).fromCache, false);
  }
});

test('reuse public V2EX/HN details across larger reply requests without saving queries or extra fields', async t => {
  const cacheDir = await fs.mkdtemp(path.join(os.tmpdir(), 'discussion-test-'));
  t.after(() => fs.rm(cacheDir, { recursive: true, force: true }));
  const calls = { topic: 0, replies: 0, search: 0, comments: 0 };
  t.mock.method(globalThis, 'fetch', async url => {
    if (url.includes('/topics/')) {
      calls.topic++;
      return Response.json([{ id: 12, title: 'Topic', replies: 2, other: 'unused-field' }]);
    }
    if (url.includes('/replies/')) {
      calls.replies++;
      return Response.json([{ content: 'A' }, { content: 'B' }]);
    }
    if (url.includes('/search?')) {
      calls.search++;
      return Response.json({ hits: [{ objectID: '42', num_comments: 2 }] });
    }
    calls.comments++;
    return Response.json({ id: 42, type: 'story', children: [{ text: 'first' }, { text: 'second' }] });
  });
  for (const n of [1, 2]) {
    const topic = await fetchV2exTopic(12, { cacheDir, replies: n });
    assert.equal(topic.replyList.length, n);
    const [hit] = await searchHackerNews('private-search-string', { cacheDir, comments: n });
    assert.equal(hit.comments.length, n);
  }
  assert.deepEqual(calls, { topic: 1, replies: 1, search: 2, comments: 1 });
  const files = await fs.readdir(cacheDir);
  assert.equal(files.length, 3);
  for (const name of files) {
    const file = path.join(cacheDir, name);
    const data = await fs.readFile(file, 'utf8');
    assert.doesNotMatch(data, /private-search-string|unused-field/);
    assert.ok(JSON.parse(data).expiresAt <= Date.now() + 30 * 60 * 1000);
    await fs.utimes(file, 1, 1);
  }
  await fetchV2exTopic(12, { cacheDir });
  await fetchV2exTopic(12, { cacheDir, useCache: false });
  assert.equal(calls.topic, 3);
  assert.equal(calls.replies, 3);
});

test('discussion details with private responses or no-cache never land on disk', async t => {
  const cacheDir = await fs.mkdtemp(path.join(os.tmpdir(), 'discussion-test-'));
  t.after(() => fs.rm(cacheDir, { recursive: true, force: true }));
  let headers = { 'Cache-Control': 'no-store' };
  t.mock.method(globalThis, 'fetch', async url =>
    Response.json(url.includes('/topics/') ? [{ title: 'test' }] : [], { headers }));
  await fetchV2exTopic(12, { cacheDir });
  headers = { 'Set-Cookie': 'fake=value' };
  await fetchV2exTopic(12, { cacheDir });
  headers = {};
  await fetchV2exTopic(12, { cacheDir, useCache: false });
  assert.deepEqual(await fs.readdir(cacheDir), []);
});
