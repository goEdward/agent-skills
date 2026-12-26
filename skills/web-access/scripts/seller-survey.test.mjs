import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import vm from 'node:vm';
import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { plan } from './seller-survey.mjs';
import { survey, evaluatePost, balanced, boundedReport, clipEvidence } from './seller-evidence.mjs';
import { parseSearchResultHtml, parseQuestionStaticHtml } from './wearesellers-scan.mjs';

const scan = fileURLToPath(new URL('./wearesellers-scan.mjs', import.meta.url));
function generated(type, ...args) {
  const line = execFileSync(process.execPath, [scan, type, '--queries', '协同,飞书', ...args], { encoding: 'utf8' }).trim();
  assert.doesNotMatch(line, /[\n\r]/);
  if (args.includes('--cdp')) return line;
  assert.match(line, /^eval ".*"$/);
  return '(' + line.slice(6, -1).replace(/\\([^])/g, (m, c) => c === '"' ? c : m) + ')()';
}
const index = id => `<div class="aw-item"><a href="/question/${id}">办公协同</a> 1 个回复 • 3 人关注 • 30 次浏览 • 发布于 2026-01-01</div>`;
const body = '<div class="content markitup-box">我们用了飞书2年，不过去年的方案有缺点。</div>';
const reply = (html, status = 200) => ({ ok: status === 200, status, text: async () => html });
const origin = 'https://www.wearesellers.com';

test('MCP single line and CDP expression produce identical compact results with no external requests', async () => {
  for (const args of [[], ['--cdp']]) {
    const code = generated('survey-js', '--pages', '1', '--terms', '中文 "测" \\词', ...args);
    const calls = [];
    const fetch = async (path, init) => {
      assert.equal(init.mode, 'same-origin');
      assert.equal(init.redirect, 'error');
      calls.push(path);
      return reply(path.startsWith('/question/') ? body : index(1) + index(2));
    };
    const run = host => vm.runInNewContext(code, { location: { origin: host }, fetch, AbortSignal, setTimeout });
    await assert.rejects(run('https://example.org'), /Wrong origin/);
    assert.equal(calls.length, 0);
    const result = await run(origin);
    assert.equal(result.indexed, 2);
    assert.equal(result.screened, 2);
    assert.equal(result.coverage, '去重候选 2 篇 → 预筛正文 2 篇 → 脚本推荐 2 篇');
    assert.equal(result.requests, 4);
    assert.equal(calls.length, 4);
    assert.ok(result.items.every(r => r.dissent && r.excerpt.includes('飞书')));
  }
});

test('current DOM extracts loaded replies only and preserves distinct sources after duplicate suppression', async () => {
  const el = (text, id) => ({ id, closest: () => null, querySelector: () => null,
    cloneNode: () => ({ querySelectorAll: () => [], textContent: text }) });
  const answer = { id: 'answer_list_43', querySelector: () => el('我们用飞书') };
  const comment = { ...el('我们用飞书', 'c9'), closest: sel => sel.startsWith('[id') ? answer : null };
  const document = { querySelectorAll: sel => sel.startsWith('div') ? [answer] : [comment, comment] };
  const out = await vm.runInNewContext(generated('comments-js'), { document, location: { origin, pathname: '/question/8' } });
  assert.equal(out.answer, 1);
  assert.equal(out.comment, 1);
  assert.equal(out.items.length, 1);
  assert.equal(out.items[0].refs[1].parent, '43');
  assert.equal(out.items[0].copies, 2);
});

test('bounded concurrency, adaptive stop and first rate limit stop subsequent batches', async () => {
  const opts = { ...plan({ queries: 'A,B,C,D' }), delay: 0 };
  const run = get => survey(opts, get, parseSearchResultHtml, parseQuestionStaticHtml);
  let active = 0, max = 0;
  const out = await run(async path => {
    max = Math.max(++active, max);
    await new Promise(r => setTimeout(r, 1));
    active--;
    return reply(path.startsWith('/question/') ? body : index(1));
  });
  assert.equal(out.indexed, 1);
  assert.equal(out.requests, 13);
  assert.equal(max, 2);
  for (const status of [403, 429]) {
    const stopped = await run(async () => reply('', status));
    assert.equal(stopped.requests, 2);
    assert.equal(stopped.stopped, 'http_' + status);
  }
  assert.throws(() => plan({ queries: 'A', concurrency: 12 }));
});

test('relevance, low-reply cases, dissent and UTF-8 output budget', () => {
  const candidates = Array.from({ length: 800 }, (_, i) => {
    const row = { id: i, title: i ? '普通帖子' : '办公协同', date: '2026-01-01',
      replies: i ? 60 : 0, opBody: i === 1 ? '我们原先用飞书，但是后来改用其他工具' : '飞书' };
    return { ...row, ...evaluatePost(row, ['办公协同','飞书'], 2026) };
  });
  const subset = balanced(candidates, 5);
  assert.ok(subset.some(r => r.id === 0));
  assert.ok(subset.some(r => r.dissent));
  assert.ok(clipEvidence('x'.repeat(400) + '飞书', ['飞书']).includes('飞书'));
  const result = boundedReport({}, candidates.map(r => ({ id: r.id, text: '讨论'.repeat(100) })));
  assert.ok(Buffer.byteLength(JSON.stringify(result)) < 7500);
  assert.equal(result.next, result.items.length);
});

test('large offline index: skip old IDs, exclusions, capped bodies, no need for model-side sorting', async () => {
  const opts = { ...plan({ queries: '协同,飞书', terms: '办公', mode: 'large', skip: '1', exclude: '招聘' }), delay: 0 };
  const pages = new Set();
  const selected = await survey(opts, async path => {
    assert.ok(!pages.has(path));
    pages.add(path);
    if (path.startsWith('/question/')) return reply(body);
    const n = Number(new URL(path, origin).searchParams.get('page'));
    if (n > 10) return reply('');
    return reply(Array.from({ length: 300 }, (_, i) => index((n - 1) * 300 + i + 1)).join('') +
      index(4000).replace('办公协同', '招聘'));
  }, parseSearchResultHtml, parseQuestionStaticHtml);
  assert.equal(selected.indexed, 2999);
  assert.equal(selected.screened, 160);
  assert.equal(selected.available, 30);
  assert.ok(Buffer.byteLength(JSON.stringify(selected)) <= 7500);
  assert.ok(!pages.has('/question/1') && !pages.has('/question/4000'));
});

test('public Node transport matches browser scoring on the same fixtures', async t => {
  const { runSurvey } = await import('./seller-survey.mjs');
  t.mock.method(globalThis, 'fetch', async url => {
    assert.equal(new URL(url).origin, origin);
    return reply(url.includes('/question/') ? body : index(1));
  });
  const opts = { queries: '协同,飞书', pages: '1' };
  const expected = await runSurvey('survey', opts, [parseSearchResultHtml, parseQuestionStaticHtml], fetch);
  const result = await vm.runInNewContext(generated('survey-js', '--pages', '1'),
    { location: { origin }, fetch: path => fetch(origin + path), AbortSignal, setTimeout });
  assert.equal(JSON.stringify(result), expected);
});

test('continuation starts after first page and login wall stops remaining requests', async () => {
  const opts = { ...plan({ queries: '协同', 'start-page': 4, concurrency: 1 }), delay: 0 };
  const paths = [];
  const result = await survey(opts, async path => {
    paths.push(path);
    return reply(path.endsWith('page=4') ? index(9) : '<title>登录</title>');
  }, parseSearchResultHtml, parseQuestionStaticHtml);
  assert.equal(result.stopped, 'access_check');
  assert.equal(result.layer, 'index');
  assert.equal(result.screened, 0);
  assert.match(result.coverage, /预筛正文 0 篇/);
  assert.doesNotMatch(result.coverage, /精华|精读/);
  assert.equal(paths.length, 2);
  assert.ok(paths[0].endsWith('page=4'));
});

test('faceted --must filtering, digit boundaries, and relevance outranking generic posts', async () => {
  const opts = { ...plan({ queries: '1月 上架慢', must: '1月|节后,上架|爆仓', max: 3, top: 3 }), delay: 0 };
  assert.deepEqual(opts.must, [['1月', '节后'], ['上架', '爆仓']]);
  assert.ok(opts.terms.includes('1月') && opts.terms.includes('上架慢'));
  assert.throws(() => plan({ queries: 'A', must: true }));

  const rows = [
    { id: 1, title: '2026新品上架节奏复盘', date: '2026-08-01', replies: 80, body: '我们实操3个月，但是11月销量涨了50%，单量200单。' },
    { id: 2, title: '1月份FBA上架慢怎么处理', date: '2024-01-10', replies: 5, body: '1月退货太多导致美西仓上架慢。' },
    { id: 3, title: '旺季货件11月入仓问题', date: '2026-02-01', replies: 40, body: '25.11月发了2箱货，上架很慢。' },
    { id: 4, title: '节后仓库情况交流', date: '2025-01-15', replies: 12, body: '节后美西爆仓严重，一直不接收。' }
  ];
  const indexHtml = rows.map(r => `<div class="aw-item"><a href="/question/${r.id}">${r.title}</a> ${r.replies} 个回复 • 10 人关注 • 200 次浏览 • 发布于 ${r.date}</div>`).join('');
  const byId = new Map(rows.map(r => [String(r.id), `<div class="content markitup-box">${r.body}</div>`]));
  const result = await survey(opts, async path => {
    if (path.startsWith('/question/')) return reply(byId.get(path.slice('/question/'.length)) || '');
    return reply(path.endsWith('page=1') ? indexHtml : '');
  }, parseSearchResultHtml, parseQuestionStaticHtml);

  assert.equal(result.mustMatched, 2);
  assert.deepEqual(result.items.map(x => x.id).sort(), ['2', '4']);
  // Verify digit boundary directly: "1月" must not match "11月"
  const nov = evaluatePost({ title: '11月爆仓', opBody: '25.11月发货上架慢', date: '2026-01-01', replies: 30 }, opts.terms, 2026, opts.must);
  assert.equal(nov.mustPass, false);
  const jan = evaluatePost({ title: '2025年1月爆仓', opBody: '1月份上架慢', date: '2025-01-10', replies: 3 }, opts.terms, 2026, opts.must);
  assert.equal(jan.mustPass, true);
  assert.ok(jan.score > nov.score);
  // Zero term hits must score 0 even with strong generic signals
  const offTopic = evaluatePost({ title: '无关标题', opBody: '我们实测了3天，但是失败了，花了500元', date: '2026-06-01', replies: 90 }, ['季节性', '情人节'], 2026);
  assert.equal(offTopic.score, 0);
});

test('survey auto-focuses shared entity tokens, rescues title-only hot posts, detects Chinese CF, and reports unexpanded comments', async (t) => {
  const opts = { ...plan({ queries: 'muse应用实践,muse 独立站,muse shopify,muse 运营', terms: 'AI,浏览器', mode: 'normal', max: 3, top: 3 }), delay: 0 };
  const deepOpts = plan({ queries: 'muse', mode: 'deep' });
  assert.ok(deepOpts.totalBudgetMs > opts.totalBudgetMs);
  assert.equal(plan({ queries: 'muse', 'budget-ms': '35000' }).totalBudgetMs, 35000);

  const rows = [
    { id: 10, title: 'Shopify 独立站收款方式对比', date: '2025-05-01', replies: 50, followers: 80, body: '我们实操独立站收款3年，用过很多渠道，但是手续费高。' },
    { id: 11, title: 'Muse 独立站运营实战', date: '2026-11-26', replies: 6, followers: 12, body: '亲测 muse 接管浏览器读竞品评论很顺手。' },
    { id: 12, title: 'Muse 有没有人在用？', date: '2026-12-01', replies: 18, followers: 25, body: '' },
  ];
  const indexHtml = rows.map(r => `<div class="aw-item"><a href="/question/${r.id}">${r.title}</a> ${r.replies} 个回复 • ${r.followers} 人关注 • 200 次浏览 • 发布于 ${r.date}</div>`).join('');
  const byId = new Map(rows.map(r => [String(r.id), r.body ? `<h1>${r.title}</h1><div class="content markitup-box">${r.body}</div>` : `<h1>${r.title}</h1><div class="content markitup-box"></div>`]));
  const result = await survey(opts, async path => {
    if (path.startsWith('/question/')) return reply(byId.get(path.slice('/question/'.length)) || '');
    return reply(path.endsWith('page=1') ? indexHtml : '');
  }, parseSearchResultHtml, parseQuestionStaticHtml);

  assert.deepEqual(result.items.map(x => x.id).sort(), ['11', '12']);
  assert.equal(result.screened, 2);
  assert.equal(result.titleOnly, 1);

  // Chinese Cloudflare challenge must stop immediately
  const cf = await survey({ ...plan({ queries: 'muse' }), delay: 0 }, async () => reply('<title>请稍候…</title>正在验证您是否是真人'), parseSearchResultHtml, parseQuestionStaticHtml);
  assert.equal(cf.stopped, 'access_check');

  // Unexpanded comments count is reported by comments-js
  const el = (text, id) => ({ id, textContent: text, closest: () => null, querySelector: () => null,
    cloneNode: () => ({ querySelectorAll: () => [], textContent: text }) });
  const answer = {
    id: 'answer_list_99',
    querySelector: sel => sel === '.markitup-box' ? el('实测好用') : sel === '.aw-add-comment' ? { textContent: '4 条评论', classList: { contains: () => true } } : sel === '.aw-comment-list' ? { querySelectorAll: () => [{}] } : null,
  };
  const document = { querySelectorAll: sel => sel.startsWith('div') ? [answer] : [] };
  const discussed = await vm.runInNewContext(generated('comments-js'), { document, location: { origin, pathname: '/question/88' } });
  assert.equal(discussed.unexpandedComments, 3);
});

test('runSurvey sends Chrome User-Agent and never caches login walls, verification pages, or private/set-cookie responses', async (t) => {
  const { runSurvey } = await import('./seller-survey.mjs');
  const cacheDir = fs.mkdtempSync(path.join(os.tmpdir(), 'seller-survey-cache-'));
  t.after(() => fs.rmSync(cacheDir, { recursive: true, force: true }));

  const seenUAs = [];
  const scenarios = new Map([
    ['101', new Response(body, { status: 200, headers: { 'Content-Type': 'text/html' } })],
    ['102', new Response('<html><body>验证您是真人</body></html>', { status: 200, headers: { 'Content-Type': 'text/html' } })],
    ['103', new Response('<html><body><form action="/account/login">请先登录</form></body></html>', { status: 200, headers: { 'Content-Type': 'text/html' } })],
    ['104', new Response('<div class="login_wall">blocked</div>', { status: 200, headers: { 'Content-Type': 'text/html' } })],
    ['105', new Response(body, { status: 200, headers: { 'Content-Type': 'text/html', 'Cache-Control': 'no-store' } })],
    ['106', new Response(body, { status: 200, headers: { 'Content-Type': 'text/html', 'Cache-Control': 'private' } })],
    ['107', new Response(body, { status: 200, headers: { 'Content-Type': 'text/html', 'Set-Cookie': 'sid=abc' } })],
  ]);

  const indexHtml = [...scenarios.keys()].map(id => index(id)).join('');
  t.mock.method(globalThis, 'fetch', async (url, init) => {
    seenUAs.push(init?.headers?.['User-Agent'] || '');
    const m = String(url).match(/\/question\/(\d+)$/);
    if (m) return scenarios.get(m[1]).clone();
    return new Response(indexHtml, { status: 200, headers: { 'Content-Type': 'text/html' } });
  });

  await runSurvey(
    'survey',
    { queries: '协同', pages: '1', max: '10', 'cache-dir': cacheDir, delay: '200' },
    [parseSearchResultHtml, parseQuestionStaticHtml], fetch,
  );
  assert.ok(seenUAs.length >= 2 && seenUAs.every(ua => /Chrome\/\d+/.test(ua)), 'expected Chrome User-Agent');

  const files = fs.readdirSync(cacheDir).filter(f => f.endsWith('.json'));
  assert.equal(files.length, 1, `expected only question 101 cached, got ${files.length}`);
  const cached = JSON.parse(fs.readFileSync(path.join(cacheDir, files[0]), 'utf8'));
  assert.equal(cached.url, 'https://www.wearesellers.com/question/101');
});

test('login walls stop dispatch, title-only candidates stay unread', async () => {
  const rows = Array.from({ length: 6 }, (_, i) => ({ id: String(i + 1), title: 'muse', replies: 5, followers: 1 }));
  const opts = { ...plan({ queries: 'muse', pages: 1, concurrency: 1 }), delay: 0 };
  const run = html => survey(opts, async () => reply(html), () => rows, parseQuestionStaticHtml);
  const blocked = await run('请先登录');
  assert.equal(blocked.stopped, 'login_wall');
  assert.equal(blocked.requests, 2);
  const titles = await run('<h1>muse</h1><div class="content markitup-box"></div>');
  assert.equal(titles.layer, 'index');
  assert.equal(titles.screened, 0);
  assert.equal(titles.titleOnly, 6);
  assert.equal(titles.unreadBodies, 6);
  assert.ok(titles.items.length);
});

test('survey --since filters stale posts before fetching bodies, returns tags/followRate, detects vendor/followUp and expand-js clicks unexpanded threads', async () => {
  const opts = { ...plan({ queries: '包装法', since: '2024', pages: 1, concurrency: 1 }), delay: 0 };
  const fetchedBodies = [];
  const rows = [
    { id: '1', title: '2019旧包装法', date: '2019-06-01', replies: 20, followers: 5 },
    { id: '2', title: '2025新包装法', date: '2025-08-01', replies: 3, followers: 12 },
  ];
  const res = await survey(opts, async path => {
    if (path.startsWith('/question/')) fetchedBodies.push(path);
    return reply(path.startsWith('/question/') ? body : rows.map(r => `<div class="aw-item"><a href="/question/${r.id}">${r.title}</a> ${r.replies} 个回复 • ${r.followers} 人关注 • 120 次浏览 • 发布于 ${r.date}</div>`).join(''));
  }, parseSearchResultHtml, parseQuestionStaticHtml);
  assert.equal(res.skippedOld, 1);
  assert.deepEqual(fetchedBodies, ['/question/2']);
  assert.deepEqual(res.items.map(x => x.id), ['2']);
  assert.equal(res.items[0].followers, 12);
  assert.equal(res.items[0].views, 120);
  assert.equal(res.items[0].followRate, 0.1);
  assert.ok(res.items[0].tags.includes('高收藏'));
  assert.ok(res.items[0].tags.includes('观点分歧'));
  assert.throws(() => plan({ queries: 'A', since: 'lastyear' }));

  const ad = evaluatePost({ title: '包装法罚款', opBody: '本文内容原创为某某代理有限公司（管理员备注）。包装法罚款很高。', date: '2025-01-01', replies: 20 }, ['包装法'], 2026);
  const real = evaluatePost({ title: '包装法罚款', opBody: '我们实操德国包装法踩坑，后来自己注销。', date: '2025-01-01', replies: 20 }, ['包装法'], 2026);
  assert.ok(real.score > ad.score);

  const slimLine = execFileSync(process.execPath, [scan, 'comments-js', '--slim'], { encoding: 'utf8' }).trim();
  assert.doesNotMatch(slimLine, /[\n\r]/);
  assert.ok(Buffer.byteLength(slimLine, 'utf8') < 3200, `expected slim < 3200B, got ${Buffer.byteLength(slimLine, 'utf8')}`);
  const code = '(' + slimLine.slice(6, -1).replace(/\\([^])/g, (m, c) => c === '"' ? c : m) + ')()';
  const mkEl = (text, id = '', meta = {}) => ({
    id, getAttribute: () => '', textContent: text, closest: () => null,
    querySelector: sel => meta[sel] || null, querySelectorAll: () => [],
    cloneNode: () => ({ querySelectorAll: () => [], textContent: text }),
  });
  const c1 = mkEl('楼中楼跟进结果', 'c1', { 'time,.aw-text-color-999': { textContent: '2026-10-15' } });
  const ans = {
    id: 'answer_list_77',
    querySelector: sel => sel === '.markitup-box' ? mkEl('实测有效')
      : sel === '.aw-add-comment' ? { textContent: '3 条评论' }
      : sel === 'time,.aw-text-color-999' ? { textContent: '2026-08-01' }
      : sel === '.aw-user-name' ? { textContent: '跨信通KXT' }
      : sel === '.aw-signature,.aw-user-intro' ? { textContent: '德国EPR合规服务商' }
      : null,
    querySelectorAll: sel => sel === '.aw-comment-list li' ? [c1] : [],
  };
  const doc = {
    querySelector: sel => sel === '.content.markitup-box' ? mkEl('主帖提问') : null,
    querySelectorAll: sel => sel === 'div.aw-item[id^="answer_list_"]' ? [ans] : [],
  };
  const out = await vm.runInNewContext(code, { document: doc, location: { origin, pathname: '/question/55' } });
  assert.equal(out.post, '55');
  assert.equal(out.op, '主帖提问');
  assert.equal(out.answer, 1);
  assert.equal(out.comment, 1);
  assert.equal(out.unexpandedComments, 2);
  assert.equal(out.answers[0].author, '跨信通KXT');
  assert.equal(out.answers[0].v, 1);
  assert.equal(out.answers[0].comments[0].text, '楼中楼跟进结果');
  assert.equal(out.answers[0].comments[0].f, 1);

  // Full comments-js also preserves maybeVendor and followUp
  const fullComment = { ...c1, closest: sel => sel.startsWith('[id') ? ans : null };
  const fullDoc = { querySelectorAll: sel => sel.startsWith('div') ? [ans] : [fullComment] };
  const fullOut = await vm.runInNewContext(generated('comments-js'), { document: fullDoc, location: { origin, pathname: '/question/55' } });
  assert.equal(fullOut.followUp, 1);
  assert.equal(fullOut.items.find(x => x.refs[0].kind === 'answer').refs[0].maybeVendor, true);
  assert.equal(fullOut.items.find(x => x.refs[0].kind === 'comment').refs[0].followUp, true);

  // expand-js clicks only answers with unexpanded comments
  for (const args of [[], ['--cdp']]) {
    const expLine = execFileSync(process.execPath, [scan, 'expand-js', ...args], { encoding: 'utf8' }).trim();
    assert.doesNotMatch(expLine, /[\n\r]/);
    const expCode = args.includes('--cdp') ? expLine : '(' + expLine.slice(6, -1).replace(/\\([^])/g, (m, c) => c === '"' ? c : m) + ')()';
    let clicks = 0;
    const rowsDom = [
      { querySelector: () => ({ textContent: '2 条评论', click: () => clicks++ }), querySelectorAll: () => [] },
      { querySelector: () => ({ textContent: '1 条评论', click: () => clicks++ }), querySelectorAll: () => [{}] },
    ];
    const expOut = vm.runInNewContext(expCode, { document: { querySelectorAll: () => rowsDom }, location: { origin } });
    assert.equal(expOut.clicked, 1);
    assert.equal(clicks, 1);
  }
});

test('real WeAreSellers DOM extracts answer/op dates, strips comment action bar, flags follow-ups, supports slim pagination and --exact-any', async () => {
  const mkNode = (text, q = {}, qa = {}) => ({
    id: '',
    getAttribute: () => '',
    textContent: text,
    classList: { contains: () => false },
    closest: () => null,
    querySelector: sel => q[sel] || null,
    querySelectorAll: sel => qa[sel] || [],
    cloneNode: () => ({ querySelectorAll: () => [], textContent: text }),
  });
  const metaP = mkNode('回复 举报 Alice • 2023-12-25 09:59', { '.pull-right': {}, '.aw-user-name': {} });
  const bodyP = mkNode('已经在封店了，悠着点');
  const realComment = {
    id: 'c_99',
    getAttribute: () => '',
    textContent: '回复 举报 Alice • 2023-12-25 09:59 已经在封店了，悠着点',
    querySelector: sel => sel === '.aw-user-name' ? { textContent: 'Alice' } : null,
    querySelectorAll: sel => sel === 'p' ? [metaP, bodyP]
      : sel.includes('span') ? [{ textContent: '回复 举报' }, { textContent: '2023-12-25 09:59' }] : [],
    closest: sel => sel.startsWith('[id') ? ans1 : null,
  };
  const ans1 = {
    id: 'answer_list_101',
    querySelector: sel => sel === '.markitup-box' ? mkNode('不要做，有专利风险')
      : sel === '.aw-add-comment' ? { textContent: '1 条评论' }
      : sel === '.aw-user-name' ? { textContent: 'SellerA' }
      : sel.includes('.mod-head .text-color-999') ? { textContent: '个人签名无日期' }
      : null,
    querySelectorAll: sel => sel === '.aw-comment-list li' ? [realComment]
      : sel.includes('.mod-footer') ? [{ textContent: '2023-09-28' }] : [],
  };
  const ans2 = {
    id: 'answer_list_102',
    querySelector: sel => sel === '.markitup-box' ? mkNode('第二条回答')
      : sel === '.aw-add-comment' ? { textContent: '0 条评论' }
      : sel === '.aw-user-name' ? { textContent: 'SellerB' } : null,
    querySelectorAll: sel => sel.includes('.mod-footer') ? [{ textContent: '2023-09-29' }] : [],
  };
  const doc = {
    querySelector: sel => sel === '.content.markitup-box' ? mkNode('缝隙清洁刷能做吗')
      : sel === '.aw-mod.aw-question-comment .mod-head h2' ? { textContent: '2 个回复' } : null,
    querySelectorAll: sel => sel === 'div.aw-item[id^="answer_list_"]' ? [ans1, ans2]
      : sel.includes('.aw-question-detail .meta') ? [{ textContent: '2023-09-27' }]
      : sel === '.aw-comment-list li' ? [realComment] : [],
  };

  const slimAll = execFileSync(process.execPath, [scan, 'comments-js', '--slim'], { encoding: 'utf8' }).trim();
  const slimCode = '(' + slimAll.slice(6, -1).replace(/\\([^])/g, (m, c) => c === '"' ? c : m) + ')()';
  const out = await vm.runInNewContext(slimCode, { document: doc, location: { origin, pathname: '/question/82044' } });
  assert.equal(out.opDate, '2023-09-27');
  assert.equal(out.replies, 2);
  assert.equal(out.answers[0].time, '2023-09-28');
  assert.equal(out.answers[0].comments[0].text, '已经在封店了，悠着点');
  assert.equal(out.answers[0].comments[0].time, '2023-12-25 09:59');
  assert.equal(out.answers[0].comments[0].f, 1);

  const slimPaged = execFileSync(process.execPath, [scan, 'comments-js', '--slim', '--offset', '0', '--limit', '1'], { encoding: 'utf8' }).trim();
  const pagedCode = '(' + slimPaged.slice(6, -1).replace(/\\([^])/g, (m, c) => c === '"' ? c : m) + ')()';
  const page0 = await vm.runInNewContext(pagedCode, { document: doc, location: { origin, pathname: '/question/82044' } });
  assert.equal(page0.answer, 1);
  assert.equal(page0.totalAnswers, 2);
  assert.equal(page0.next, 1);

  const fullOut = await vm.runInNewContext(generated('comments-js'), { document: doc, location: { origin, pathname: '/question/82044' } });
  assert.equal(fullOut.opDate, '2023-09-27');
  assert.equal(fullOut.repliesOnPage, 2);
  assert.equal(fullOut.followUp, 1);
  assert.equal(fullOut.items.find(x => x.refs[0].kind === 'comment').excerpt, '已经在封店了，悠着点');

  const exactOpts = { ...plan({ queries: '真空压缩袋,缝隙刷', 'exact-any': true, pages: 1, concurrency: 1 }), delay: 0 };
  const exactRows = [
    { id: '1', title: '怎么刷高质量review', date: '2025-01-01', replies: 10, followers: 2 },
    { id: '2', title: '真空压缩袋红海复盘', date: '2025-01-01', replies: 5, followers: 10 },
  ];
  const exactRes = await survey(exactOpts, async path => reply(path.startsWith('/question/') ? body : ''), (html, kw) => kw === '真空压缩袋' ? exactRows : [], parseQuestionStaticHtml);
  assert.equal(exactRes.skippedLoose, 1);
  assert.deepEqual(exactRes.items.map(x => x.id), ['2']);
});

test('prescreen weak titles but never pad recommendations with irrelevant posts', async () => {
  const opts = { ...plan({ queries: '协同', pages: 1, top: 4 }), delay: 0 };
  const rows = ['1','2','3','4'].map(id => ({ id, title: '普通话题', replies: 2 }));
  for (const hits of [0, 2]) {
    const out = await survey(opts, async path => reply(path.startsWith('/question/') &&
      Number(path.split('/').at(-1)) <= hits ? '团队协同' : '无关内容'), () => rows,
      opBody => ({ ok: true, opBody }));
    assert.equal(out.screened, 4);
    assert.equal(out.items.length, hits);
    assert.equal(out.nonPositive, 4 - hits);
    assert.ok(out.items.every(r => r.score > 0));
  }
});
