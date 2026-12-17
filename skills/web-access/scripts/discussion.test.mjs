import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import path from 'node:path';
import os from 'node:os';
import { fetchV2exTopic, searchHackerNews, fetchHnItem, searchV2ex } from './fetch-clean.mjs';

test('V2EX URL, full cached replies, sampling and delayed index counts', async (t) => {
  const cacheDir = await fs.mkdtemp(path.join(os.tmpdir(), 'forum-'));
  t.after(() => fs.rm(cacheDir, { recursive: true, force: true }));
  const rows = Array.from({ length: 5 }, (_, i) => ({
    id: i + 90,
    member: { username: i === 2 ? 'op' : 'reader' },
    content: i === 4 ? '甲'.repeat(240) + '已失效' : 'ok',
  }));
  let calls = 0;
  t.mock.method(globalThis, 'fetch', async (url) => {
    calls++;
    if (url.includes('/search?')) return Response.json({ hits: [{ _source: { id: 123, replies: 0 } }] });
    assert.ok(url.endsWith('=123'));
    return Response.json(
      url.includes('topics/') ? [{ id: 123, title: 'test', member: { username: 'op' }, replies: 5 }] : rows,
    );
  });
  const read = (opts) => fetchV2exTopic('https://www.v2ex.com/t/123?p=2', { cacheDir, ...opts });
  const item = await read({ mode: 'spread', replies: 3 });
  assert.deepEqual(
    item.replyList.map((r) => r.floor),
    [1, 3, 5],
  );
  assert.equal(item.truncatedReplies, 1);
  assert.equal((await read({ mode: 'last', replies: 1 })).replyList[0].originalChars, 243);
  assert.equal((await read({ mode: 'author' })).replyList[0].id, 92);
  assert.equal((await read({ mode: 'keyword', keyword: '失效' })).replyList[0].id, 94);
  assert.match((await read({ replyId: 94 })).replyList[0].content, /已失效$/);
  assert.equal((await read({ mode: 'all', full: true })).truncatedReplies, 0);
  assert.equal(calls, 2);
  const result = await searchV2ex('test', {
    cacheDir,
    verifyCounts: true,
    minReplies: 3,
    repliesPerTopic: 2,
  });
  assert.equal(result.topics[0].replies, 5);
  await assert.rejects(fetchV2exTopic('123abc'), /Invalid/);
});

test('HN nested children, redaction and explicit errors', async (t) => {
  t.mock.method(globalThis, 'fetch', async (url) => {
    if (url.includes('/search?'))
      return Response.json({
        hits: [{ objectID: '5', num_comments: 3, url: 'https://example.org/?token=fake' }],
      });
    if (url.endsWith('/5')) return new Response('', { status: 503 });
    return Response.json({ children: [{ id: 1, text: 'ok', children: [{ id: 2, text: 'child' }] }] });
  });
  const [item] = await searchHackerNews('test', { useCache: false });
  assert.equal(item.status, 'partial');
  assert.match(item.error, /503/);
  assert.doesNotMatch(item.externalUrl, /fake/);
  const child = await fetchHnItem(7, { useCache: false, replyId: 2 });
  assert.equal(child.comments[0].parentId, 1);
  assert.equal(child.comments[0].depth, 1);
});
