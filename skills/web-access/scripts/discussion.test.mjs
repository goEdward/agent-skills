import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import path from 'node:path';
import os from 'node:os';
import {
  fetchV2exTopic,
  formatBudgetedBlocks,
  searchHackerNews,
  fetchHnItem,
  searchV2ex,
} from './fetch-clean.mjs';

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
    return Response.json({ id: Number(url.split('/').at(-1)), type: 'story', children: [{ id: 1, text: 'ok', children: [{ id: 2, text: 'child' }] }] });
  });
  const [item] = await searchHackerNews('test', { useCache: false });
  assert.equal(item.status, 'partial');
  assert.match(item.error, /503/);
  assert.doesNotMatch(item.externalUrl, /fake/);
  const child = await fetchHnItem(7, { useCache: false, replyId: 2 });
  assert.equal(child.comments[0].parentId, 1);
  assert.equal(child.comments[0].depth, 1);
});

test('V2EX fetches topic+replies concurrently, deduplicates multi-query hits, and stops on 429', async (t) => {
  let inflightSingle = 0,
    maxSingle = 0;
  let topicDetailCalls = 0;
  t.mock.method(globalThis, 'fetch', async (url) => {
    if (url.includes('/api/search?')) {
      const q = new URL(url).searchParams.get('q');
      if (q === 'q1') {
        return Response.json({
          total: 2,
          hits: [
            { _source: { id: 10, title: 'T10', replies: 5 } },
            { _source: { id: 20, title: 'T20', replies: 6 } },
          ],
        });
      }
      return Response.json({
        total: 3,
        hits: [
          { _source: { id: 20, title: 'T20-dup', replies: 6 } },
          { _source: { id: 30, title: 'T30', replies: 7 } },
          { _source: { id: 40, title: 'T40', replies: 8 } },
        ],
      });
    }
    if (url.includes('=10') && !url.includes('40')) {
      inflightSingle++;
      maxSingle = Math.max(maxSingle, inflightSingle);
      await new Promise((r) => setTimeout(r, 15));
      inflightSingle--;
    }
    if (url.includes('/topics/show.json')) {
      topicDetailCalls++;
      const id = Number(new URL(url).searchParams.get('id'));
      if (id === 30) return new Response('rate limited', { status: 429 });
      return Response.json([{ id, title: `Topic ${id}`, replies: 1, member: { username: 'u' }, content: 'body' }]);
    }
    if (url.includes('/replies/show.json')) {
      const id = Number(new URL(url).searchParams.get('topic_id'));
      if (id === 30) return new Response('rate limited', { status: 429 });
      return Response.json([{ id: id * 10, member: { username: 'r' }, content: `reply ${id}` }]);
    }
    return new Response('{}', { status: 404 });
  });

  const single = await fetchV2exTopic(10, { useCache: false, replies: 5 });
  assert.equal(single.id, 10);
  assert.equal(maxSingle, 2);

  topicDetailCalls = 0;
  const multi = await searchV2ex(['q1', 'q2'], {
    useCache: false,
    limit: 4,
    repliesPerTopic: 5,
    concurrency: 1,
  });
  assert.deepEqual(multi.queries, ['q1', 'q2']);
  assert.equal(multi.deduped, 1);
  // Order interleaved: 10 (q1[0]), 20 (q2[0]), 30 (q2[1] -> 429), 40 (skipped by circuit breaker)
  assert.deepEqual(
    multi.topics.map((x) => x.id),
    [10, 20, 30, 40],
  );
  assert.equal(topicDetailCalls, 3);
  assert.equal(multi.topics[3].status, 'index_only');
});

test('HN deduplicates multi-query hits, runs bounded concurrency, and formats with char budget', async (t) => {
  let busy = 0,
    maxBusy = 0;
  t.mock.method(globalThis, 'fetch', async (url) => {
    if (url.includes('/api/v1/search?')) {
      const q = new URL(url).searchParams.get('query');
      if (q === 'a') {
        return Response.json({
          hits: [
            { objectID: '1', title: 'One', points: 10, num_comments: 1 },
            { objectID: '2', title: 'Two', points: 20, num_comments: 1 },
          ],
        });
      }
      return Response.json({
        hits: [
          { objectID: '2', title: 'Two', points: 20, num_comments: 1 },
          { objectID: '3', title: 'Three', points: 30, num_comments: 1 },
        ],
      });
    }
    busy++;
    maxBusy = Math.max(maxBusy, busy);
    await new Promise((r) => setTimeout(r, 15));
    busy--;
    return Response.json({ id: Number(url.split('/').at(-1)), type: 'story', children: [{ id: 1, author: 'a', text: 'x'.repeat(120) }] });
  });
  const items = await searchHackerNews(['a', 'b'], { useCache: false, limit: 3, concurrency: 2 });
  assert.equal(items.length, 3);
  assert.deepEqual(
    items.map((x) => x.id),
    ['1', '2', '3'],
  );
  assert.equal(maxBusy, 2);

  const budgeted = formatBudgetedBlocks(
    items,
    (it) => `ITEM ${it.id}: ${'z'.repeat(80)}`,
    (it) => `- [${it.id}] ${it.title}`,
    120,
  );
  assert.match(budgeted, /ITEM 1:/);
  assert.match(budgeted, /omitted 2 item\(s\)/);
  assert.match(budgeted, /- \[2\] Two/);
});

test('V2EX reranks promo spam below substantive discussions, supports previewChars, and HN supports since/sort', async (t) => {
  const requestedUrls = [];
  t.mock.method(globalThis, 'fetch', async (url) => {
    requestedUrls.push(String(url));
    if (url.includes('/api/search?')) {
      return Response.json({
        total: 3,
        hits: [
          { _source: { id: 101, title: '分享个 muse 邀请码', content: '邀请码：ABC123，双方各得 10 亿词元', replies: 20 } },
          { _source: { id: 102, title: '你们都用 muse 做什么', content: '实测下来每天跑定时任务和监控，感觉很实用，分享几个真实玩法。'.repeat(4), replies: 8 } },
          { _source: { id: 103, title: '邀请码接力', content: '接力一下 10 亿词元', replies: 30 } },
        ],
      });
    }
    if (url.includes('/topics/show.json')) {
      const id = Number(new URL(url).searchParams.get('id'));
      return Response.json([{ id, title: `Topic ${id}`, replies: 1, member: { username: 'u' }, content: '主'.repeat(400) }]);
    }
    if (url.includes('/replies/show.json')) {
      return Response.json([{ id: 1, member: { username: 'r' }, content: '回'.repeat(350) }]);
    }
    if (url.includes('hn.algolia.com/api/v1/search_by_date')) {
      return Response.json({ hits: [{ objectID: '99', created_at: '2026-09-02', title: 'Fresh Muse', points: 10, num_comments: 0 }] });
    }
    if (url.includes('hn.algolia.com/api/v1/items/99')) {
      return Response.json({ id: Number(url.split('/').at(-1)), type: 'story', children: [] });
    }
    return new Response('{}', { status: 404 });
  });

  const v2 = await searchV2ex('muse 做什么', { useCache: false, limit: 3, repliesPerTopic: 1, previewChars: 500 });
  assert.equal(v2.topics[0].id, 102);
  assert.equal(v2.topics[0].truncated, false);
  assert.equal(v2.topics[0].replyList[0].truncated, false);

  const hn = await searchHackerNews('Meta Muse', { useCache: false, since: '2026-09-01', sort: 'date', comments: 1 });
  assert.equal(hn[0].id, '99');
  const hnSearchUrl = requestedUrls.find((u) => u.includes('search_by_date'));
  assert.ok(hnSearchUrl, 'expected search_by_date endpoint');
  assert.match(hnSearchUrl, /numericFilters=created_at_i%3E%3D\d+/);
});

test('HN preserves unfetched items as index_only when stopping early on rate limit', async (t) => {
  let detailCalls = 0;
  t.mock.method(globalThis, 'fetch', async (url) => {
    if (url.includes('/api/v1/search?')) {
      return Response.json({
        hits: [
          { objectID: '11', title: 'First', points: 10, num_comments: 1, created_at: '2026-09-01T00:00:00Z' },
          { objectID: '22', title: 'Rate Limited', points: 20, num_comments: 2, created_at: '2026-09-02T00:00:00Z' },
          { objectID: '33', title: 'Skipped Third', points: 30, num_comments: 3, created_at: '2026-09-03T00:00:00Z' },
        ],
      });
    }
    detailCalls++;
    if (url.endsWith('/22')) return new Response('rate limited', { status: 429 });
    return Response.json({ id: Number(url.split('/').at(-1)), type: 'story', children: [{ id: 1, author: 'u', text: 'hello' }] });
  });

  const items = await searchHackerNews('rate-test', { useCache: false, limit: 3, concurrency: 1, comments: 2 });
  assert.equal(detailCalls, 2);
  assert.deepEqual(items.map((x) => x.id), ['11', '22', '33']);
  assert.equal(items[0].status, 'retrieved');
  assert.equal(items[1].status, 'partial');
  assert.match(items[1].error, /429/);
  assert.equal(items[2].status, 'index_only');
  assert.equal(items[2].title, 'Skipped Third');
});

test('V2EX selects relevant experience before promotions without losing promo searches', async t => {
  const topics = [
    { id: 1, title: '示例服务 注册送额度', content: '回帖领福利。'.repeat(90) },
    { id: 2, title: '其他工具体验', content: '偶尔试过示例服务。' },
    { id: 3, title: '示例服务使用体验', content: '有时需要重试。' },
  ];
  t.mock.method(globalThis, 'fetch', async url => {
    assert.ok(url.includes('/api/search?'));
    return Response.json({ total: topics.length, hits: topics.map(_source => ({ _source })) });
  });
  const search = async query => (await searchV2ex(query, { useCache: false })).topics.map(t => t.id);
  assert.deepEqual(await search('示例服务'), [3, 2, 1]);
  assert.equal((await search('示例服务 福利'))[0], 1);
});

test('known old HN story retains only dated updates within inclusive UTC days before sampling', async t => {
  const dates = ['2025-12-31T23:59:59Z', '2026-01-01T00:00:00Z', '2026-01-02T07:59:59+08:00', '2026-01-02T00:00:00Z', null];
  t.mock.method(globalThis, 'fetch', async () => Response.json({
    id: 3, type: 'story', created_at: '2023-07-02',
    children: dates.map((created_at, i) => ({ id: i + 11, created_at, text: 'update' })),
  }));
  const opts = { since: '2026-01-01', until: '2026-01-01', useCache: false };
  const item = await fetchHnItem(3, opts);
  assert.equal(item.created, '2023-07-02');
  assert.deepEqual(item.comments.map(r => r.id), [12, 13]);
  assert.deepEqual([item.retrieved, item.inWindow, item.unknownDates, item.outsideWindow], [5, 2, 1, 2]);
  assert.equal((await fetchHnItem(3, { ...opts, mode: 'last', comments: 1 })).comments[0].id, 13);
  assert.equal((await fetchHnItem(3, { ...opts, replyId: 14 })).returned, 0);
});

test('V2EX timestamp projection and cross-query attribution survive detail loading', async t => {
  const created = Date.parse('2026-01-01T00:00:00Z') / 1000;
  t.mock.method(globalThis, 'fetch', async href => {
    if (href.includes('/api/search?')) {
      assert.equal(new URL(href).searchParams.get('lte'), String(created + 86399));
      return Response.json({ hits: [
        { _source: { id: 10, created: '2026-01-01T08:00:00' } },
        { _source: { id: 11, created: '2026-01-03' } }, { _source: { id: 12 } },
      ] });
    }
    if (href.includes('/topics/')) return Response.json([{ id: 10, title: 'update', created }]);
    return Response.json([{ id: 1, created, content: 'ok' }, { id: 2, content: 'unknown' },
      { id: 3, created: created + 86400, content: 'too late' }]);
  });
  const data = await searchV2ex(['版本', 'version'], { useCache: false, since: '2026-01-01', until: '2026-01-01', repliesPerTopic: 2 });
  assert.equal(data.topics.length, 1);
  assert.deepEqual(data.topics[0].queryIndices, [1, 2]);
  assert.deepEqual(data.topics[0].replyList.map(r => r.createdAt), ['2026-01-01T00:00:00.000Z']);
  assert.equal(data.topics[0].unknownDates, 1);
  assert.equal(data.queryStats[0].unknownDates, 1);
});

test('V2EX fills rejected slots with a bounded number of verified candidates', async t => {
  let checked = [], qualified = 3;
  t.mock.method(globalThis,'fetch',async href=>{
    const url = new URL(href);
    if (url.pathname === '/api/search') return Response.json({hits:[1,2,3,4,5].map(id=>({_source:{id,replies:0}}))});
    const id = Number(url.searchParams.get('id') || url.searchParams.get('topic_id'));
    const replies = id === qualified ? 6 : 1;
    if (href.includes('/topics/')) {
      checked.push(id);
      return Response.json([{id,title:'test',replies}]);
    }
    return Response.json(Array.from({length:replies},(_,i)=>({id:i+1,content:'ok'})));
  });
  const search=()=>searchV2ex('test',{useCache:false,verifyCounts:true,repliesPerTopic:2,minReplies:3,limit:2});
  const result=await search();
  assert.deepEqual(result.topics.map(t=>t.id),[3]);
  assert.equal(result.rejectedReplies,3);
  assert.equal(result.checked,4);
  assert.equal(checked.length,4);
  qualified=5;
  checked=[];
  assert.equal((await search()).topics.length,0);
  assert.equal(checked.includes(5),false);
});

test('V2EX detail timestamp decides when the zone-less index straddles midnight', async t => {
  t.mock.method(globalThis,'fetch',async href=>{
    if (href.includes('/api/search')) return Response.json({hits:[1,2].map(id=>({_source:{id,created:'2026-12-16T02:42:00'}}))});
    if (href.includes('/replies/')) return Response.json([]);
    const id = Number(new URL(href).searchParams.get('id'));
    const created=Date.parse(id===1?'2026-12-15T18:42:00Z':'2026-12-16T17:00:00Z')/1000;
    return Response.json([{id,title:'test',created,replies:0}]);
  });
  const search=timezone=>searchV2ex('test',{useCache:false,limit:1,repliesPerTopic:2,
    since:'2026-12-16',until:'2026-12-16',timezone});
  assert.deepEqual((await search('UTC')).topics.map(t=>t.id),[2]);
  assert.deepEqual((await search('Asia/Shanghai')).topics.map(t=>t.id),[1]);
});

test('V2EX restriction on replies wins over a simultaneous topic error and stops refill', async t => {
  const calls=[];
  t.mock.method(globalThis,'fetch',async href=>{
    calls.push(href);
    if (href.includes('/api/search')) return Response.json({hits:[1,2,3].map(id=>({_source:{id}}))});
    return new Response('',{status:href.includes('/replies/') ? 429 : 504});
  });
  const r=await searchV2ex('example',{useCache:false,concurrency:1,limit:2,
    minReplies:2,verifyCounts:true,repliesPerTopic:2,retries:0});
  assert.equal(calls.length,3);
  assert.match(r.topics[0].error,/429/);
  assert.equal(r.topics[1].status,'index_only');
});

test('V2EX excludes confirmed out-of-window topics even if the reply endpoint fails', async t => {
  t.mock.method(globalThis,'fetch',async href=>{
    if (href.includes('/api/search')) return Response.json({hits:[{_source:{id:1,created:'2026-12-16'}}]});
    if (href.includes('/replies/')) return new Response('',{status:504});
    return Response.json([{id:1,title:'test',created:Date.parse('2026-12-16T17:00:00Z')/1000}]);
  });
  const result=await searchV2ex('test',{useCache:false,until:'2026-12-16',timezone:'Asia/Shanghai',
    repliesPerTopic:2,retries:0});
  assert.equal(result.rejectedDate,1);
  assert.equal(result.topics.length,0);
  assert.match(result.queryErrors[0].error,/504/);
});

test('mixed uses existing rows for concrete cases, counterexamples, OP updates and spread', async () => {
  const { selectReplies } = await import('./lib/discussion.mjs');
  for (const key of ['content', 'text']) {
    const rows = Array.from({ length: 122 }, (_, i) => ({
      id: i + 1, [key === 'content' ? 'member' : 'author']: [6, 97].includes(i) ? 'op' : 'reader',
      [key]: ({ 3: '维修需要多久？', 17: '我用了两周，维修更换了配件', 41: '安装失败，已回滚', 63: 'Specific Signal' })[i] || 'ok',
    }));
    const pick = opts => selectReplies(rows, rows.length, 6, 'op', { mode: 'mixed', ...opts }, key)
      .selected.map(r => r.id);
    const ids = pick({ keyword: 'signal' });
    assert.deepEqual(new Set(ids), new Set([64, 18, 42, 98, 1, 122]));
    assert.ok(pick({}).includes(18));
    assert.deepEqual(pick({ replyId: 5 }), [5]);
    assert.equal(new Set(pick({ keyword: '维修' })).size, 6);
  }
});
