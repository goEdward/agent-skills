import { test } from 'node:test';
import assert from 'node:assert/strict';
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
  const expected = await runSurvey('survey', opts, [parseSearchResultHtml, parseQuestionStaticHtml]);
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
