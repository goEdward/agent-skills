import assert from 'node:assert/strict';
import { test } from 'node:test';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { parseConfiguredPort } from './browser-discovery.mjs';
import { fetchCleanPage, fetchHnItem, searchV2ex, searchHackerNews } from './fetch-clean.mjs';
import { safeFetch, safeResolveUrl } from './lib/http-client.mjs';
import { classifyUrlForJina, redactUrl } from './url-safety.mjs';
import { checkSellerPolicy, probeQueries } from './wearesellers-scan.mjs';
import { plan } from './seller-survey.mjs';
import { survey } from './seller-evidence.mjs';
import { runResearchBatch } from './research-batch.mjs';

const url = 'https://example.org/a';
function temp(t) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'coverage-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  return dir;
}

test('fixed port, incomplete dates, ambiguous seller policy and unsupported responses', async t => {
  assert.equal(parseConfiguredPort('65535'), 65535);
  for (const value of ['0', '65536', '99a', '5.5']) assert.throws(() => parseConfiguredPort(value));
  const fetch = t.mock.method(globalThis, 'fetch', async () => { throw Error('Unexpected HTTP'); });
  for (const search of [searchV2ex, searchHackerNews]) {
    await assert.rejects(search('demo', { since: '2025-02-29' }), /since/);
  }
  assert.throws(() => plan({ queries: 'a', since: '2024-02-30' }));
  await assert.rejects(runResearchBatch({ urls: [url] }, { since: '2025-13-01' }), /since/);
  assert.equal(fetch.mock.callCount(), 0);
  const header = x => '---\ndomain: wearesellers.com\n' + x + '\n---\n';
  for (const x of ['browser_only: True # note', 'browser_only : TRUE', 'browser_only: yes',
                   'browser_only: false\nbrowser_only: true', 'domain: example.org']) {
    assert.throws(() => checkSellerPolicy(header(x)), /Browser only/);
  }
  checkSellerPolicy(header('browser_only: FALSE # explicit'));
  assert.equal((await probeQueries({ queries: 'a' }, async () => new Response('unexpected'))).results[0].status, 'parse_error');
});

test('seller survey preserves failed query and unknown dates separately', async () => {
  const options = { ...plan({ queries: 'a,b', pages: 1, since: '2024-02-29' }), delay: 0 };
  const data = await survey(options, async p => new Response('index', { status: p.includes('q=a') ? 500 : 200 }),
    () => ['unknown', '2024', '2024-02-30', '2024-02-28'].map((date, id) => ({id, date, title: 'a'})));
  assert.equal(data.incompleteQueries[0].query, 'a');
  assert.equal(data.skippedUnknown, 3);
  assert.equal(data.skippedOld, 1);
  assert.equal(data.indexed, 0);
});

test('discussions preserve successful queries and refuse mismatched detail IDs', async t => {
  t.mock.method(globalThis, 'fetch', async href => {
    if (href.includes('/items/')) return Response.json({ id: 999, type: 'story', children: [] });
    if (href.includes('=bad')) return Response.json({ error: 'bad data', hits: [] });
    if (href.includes('=limited')) return new Response('', {status: 403});
    if (href.includes('sov2ex')) return Response.json({ hits: [{_source: { id: 1 }}] });
    return Response.json({ hits: [{ objectID: '1' }] });
  });
  const cacheDir = temp(t);
  const res = await runResearchBatch({ hn: ['good', 'bad'], v2ex: ['good', 'bad'] }, { cacheDir, replies: 0 });
  assert.equal(res.v2ex.topics.length, 1);
  assert.match(res.hn[0].error, /Invalid HN/);
  assert.equal(res.coverage.channelErrors, 2);
  assert.equal((await fetchHnItem(1, { cacheDir })).status, 'partial');
  assert.deepEqual(fs.readdirSync(cacheDir), []);
  const hn = await searchHackerNews(['good', 'limited', 'skipped'], {concurrency: 1});
  assert.equal(hn.queryErrors.length, 2);
  assert.equal(hn[0].status, 'index_only');
});

test('nested and opaque URLs are withheld and never forwarded', () => {
  for (const input of [url + '#x=1%26token%3DFAKE', url + '?q=' + encodeURIComponent('{"token":"FAKE"}'),
    url + '?q=' + encodeURIComponent(encodeURIComponent('https://example.org/login/FAKE')),
    url + '/%2573ession/FAKE', 'file:///FAKE']) {
    assert.equal(classifyUrlForJina(input).ok, false);
    assert.doesNotMatch(redactUrl(input), /FAKE/);
  }
});

test('restricted and partial bodies, redirect destinations, vary, sensitive headers', async t => {
  let status = 403;
  let headers = {};
  const request = t.mock.method(globalThis, 'fetch', async () => new Response('body', { status, headers }));
  await assert.rejects(safeFetch(url, { headers: { Authorization: 'secret' } }), /header/);
  assert.equal(request.mock.callCount(), 0);
  for (status of [401,403,429]) {
    const blockedHosts = new Set();
    assert.equal((await safeFetch(url, { blockedHosts, maxBytes: 1 })).status, status);
    assert.ok(blockedHosts.has('example.org'));
    assert.equal((await safeResolveUrl(url)).status, status);
    assert.equal(request.mock.calls.at(-1).arguments[1].method, 'HEAD');
  }
  status = 302;
  headers = { location: url };
  await assert.rejects(safeResolveUrl('https://example.net', { blockedHosts: new Set(['example.org']) }), /restriction/);
  status = 200;
  headers = { vary: '*' };
  assert.equal((await safeFetch(url)).cacheable, false);
  assert.equal((await safeResolveUrl('https://tinyurl.com/test')).issue, 'unresolved_broker');
  headers = { 'Content-Range': 'bytes 0-3/8' };
  assert.equal((await fetchCleanPage(url, {useCache: false})).issue, 'partial_response');
});

test('older responses cannot overwrite a private refresh; disabled cache never touches disk', async t => {
  let release;
  const cacheDir = path.join(temp(t), 'cache');
  let n = 0;
  t.mock.method(globalThis, 'fetch', async () => {
    if (++n === 1) await new Promise(resolve => { release = resolve; });
    if (n === 2 && release) {
      release = null;
      return new Response('private', {headers: {'Cache-Control':'no-store'}});
    }
    return new Response('<main><div style="display:none">OLD</div><a href="/a">https://example.org/?token=FAKE</a></main>', {headers: {'Content-Type': 'text/html'}});
  });
  const slow = fetchCleanPage(url, { cacheDir });
  const finish = release;
  await fetchCleanPage(url, { cacheDir, refresh: true });
  finish();
  await slow;
  assert.deepEqual(fs.readdirSync(cacheDir), []);
  const disabled = path.join(cacheDir, 'disabled');
  const res = await fetchCleanPage(url, { cacheDir: disabled, useCache: false });
  assert.doesNotMatch(res.text, /OLD|FAKE/);
  assert.equal(fs.existsSync(disabled), false);
});

test('social URL boundaries, nested readers and redirects stop before network dispatch', async t => {
  const { blockedNavigation } = await import('./url-safety.mjs');
  const { validateFetchUrl } = await import('./lib/site-policy.mjs');
  const mock = t.mock.method(globalThis, 'fetch', async () => Response.redirect('https://mobile.twitter.com/post'));
  for (const host of ['x.com', 'api.x.com.', 'TWITTER.com', 'mobile.twitter.com', 't.co']) {
    const target = 'https://' + host + '/1';
    assert.ok(blockedNavigation('view-source:' + target));
    for (const value of [target, 'https://r.jina.ai/' + encodeURIComponent(target)]) {
      assert.throws(() => validateFetchUrl(value), { code: 'X_BLOCKED' });
      assert.equal(classifyUrlForJina(value).ok, false);
    }
  }
  assert.equal(blockedNavigation('https://examplex.com/'), false);
  assert.equal(classifyUrlForJina('https://m.wearesellers.com/').ok, false);
  assert.equal(mock.mock.callCount(), 0);
  await assert.rejects(safeFetch(url), { code: 'X_BLOCKED' });
  assert.equal(mock.mock.callCount(), 1);
});

test('all packaged seller policies deny direct access and imports default to no transport', async t => {
  const mock = t.mock.method(globalThis, 'fetch', async () => { throw Error('Unexpected HTTP'); });
  for (const prefix of ['', 'agents/antigravity/', 'agents/codex/']) {
    const policy = new URL('../' + prefix + 'references/site-patterns/wearesellers.com.md', import.meta.url);
    assert.throws(() => checkSellerPolicy(fs.readFileSync(policy, 'utf8')), /Browser only/);
  }
  assert.throws(() => checkSellerPolicy('---\ndomain: wearesellers.com\n---\n'), /Browser only/);
  const { runSurvey } = await import('./seller-survey.mjs');
  await assert.rejects(runSurvey('survey', { queries: 'example' }, []), /Browser only/);
  await assert.rejects(probeQueries({ queries: 'example' }), /Browser only/);
  const result = await runResearchBatch({ wearesellers: ['example'] });
  assert.match(result.errors.wearesellers, /Browser only/);
  assert.equal(mock.mock.callCount(), 0);
});

test('invalid and reversed dates are rejected before any channel starts', async t => {
  const mock = t.mock.method(globalThis, 'fetch', async () => { throw Error('Unexpected HTTP'); });
  for (const until of ['2026-02-29', '2026-03-01']) {
    await assert.rejects(runResearchBatch({ hn: ['x'], urls: [url] }, { since: '2026-03-02', until }), /until/);
  }
  assert.equal(mock.mock.callCount(), 0);
});
