import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { normalizeSearchResponse, searchConfig, searchWeb } from './search-api.mjs';

const result = (title, url, extra = {}) => ({ title, url, ...extra });

test('normalizes provider results and limits result fields', () => {
  const rows = normalizeSearchResponse('exa', { results: [
    result('Title', 'https://example.com/a', { highlights: ['A useful passage'] }),
    result('Unsafe', 'javascript:alert(1)'),
  ] });
  assert.deepEqual(rows, [{ title: 'Title', url: 'https://example.com/a',
    snippet: 'A useful passage', publishedDate: null, provider: 'exa' }]);
});

test('auto uses Exa first and falls back to Tavily on service failure', async () => {
  const calls = [];
  const fetchImpl = async (url, options) => {
    calls.push({ url, options });
    if (url.includes('exa.ai')) return { ok: false, status: 429, json: async () => ({ error: 'private detail' }) };
    return { ok: true, status: 200, json: async () => ({ results: [result('Tavily result', 'https://tavily.example/a', { content: 'Snippet' })] }) };
  };
  const output = await searchWeb('public topic', { provider: 'auto', exaKey: 'exa-test-key', tavilyKey: 'tavily-test-key', fetchImpl });
  assert.equal(calls.length, 2);
  assert.match(calls[0].url, /api\.exa\.ai\/search$/);
  assert.equal(calls[0].options.headers['x-api-key'], 'exa-test-key');
  assert.match(calls[1].url, /api\.tavily\.com\/search$/);
  assert.equal(calls[1].options.headers.authorization, 'Bearer tavily-test-key');
  assert.equal(output.provider, 'tavily');
  assert.equal(output.fallback, true);
  assert.equal(output.results[0].snippet, 'Snippet');
  assert.doesNotMatch(JSON.stringify(output), /test-key|private detail/);
});

test('auto calls only Exa when it returns results', async () => {
  const calls = [];
  const output = await searchWeb('topic', { provider: 'auto', exaKey: 'exa-test-key', tavilyKey: 'tavily-test-key',
    fetchImpl: async (url) => { calls.push(url); return { ok: true, status: 200,
      json: async () => ({ results: [result('Exa result', 'https://exa.example/a')] }) }; } });
  assert.equal(calls.length, 1);
  assert.equal(output.provider, 'exa');
  assert.equal(output.fallback, false);
});

test('explicit parallel mode runs both providers and deduplicates URLs', async () => {
  const started = [];
  const output = await searchWeb('topic', { provider: 'both', exaKey: 'exa-test-key', tavilyKey: 'tavily-test-key',
    fetchImpl: async (url) => {
      started.push(url);
      const exa = url.includes('exa.ai');
      return { ok: true, status: 200, json: async () => ({ results: [result(exa ? 'Exa' : 'Tavily',
        exa ? 'https://example.com/a?utm_source=exa' : 'https://example.com/a', { content: exa ? 'A' : 'B' })] }) };
    } });
  assert.equal(started.length, 2);
  assert.equal(output.results.length, 1);
  assert.deepEqual(output.results[0].providers, ['exa', 'tavily']);
});

test('does not disclose keys in missing-key and request errors', async () => {
  await assert.rejects(searchWeb('topic', { provider: 'auto' }), /No search API key configured/);
  await assert.rejects(searchWeb('topic', { provider: 'exa', exaKey: 'exa-test-key',
    fetchImpl: async () => ({ ok: false, status: 401, json: async () => ({ error: 'exa-test-key rejected' }) }) }),
  error => error.message === 'exa search failed with HTTP 401' && !error.message.includes('exa-test-key'));
});

test('reads provider keys and preference from external config.env', t => {
  const home = fs.mkdtempSync(path.join(os.tmpdir(), 'web-search-config-'));
  t.after(() => fs.rmSync(home, { recursive: true, force: true }));
  fs.mkdirSync(path.join(home, '.web-access'));
  fs.writeFileSync(path.join(home, '.web-access', 'config.env'),
    'WEB_ACCESS_SEARCH_PROVIDER=auto\nKEENABLE_API_KEY=demo\nEXA_API_KEY=exa-test-key\nTAVILY_API_KEY=tavily-test-key\n', { mode: 0o600 });
  assert.deepEqual(searchConfig(home), { keenableKey: 'demo', exaKey: 'exa-test-key', tavilyKey: 'tavily-test-key', preference: 'auto' });
});

function replay(provider, ...responses) {
  return searchWeb('topic', { provider, exaKey: 'test', tavilyKey: 'test', fetchImpl: async () => {
    const body = responses.shift();
    const status = typeof body === 'number' ? body : 200;
    return { ok: status === 200, status, json: async () => {
      if (body === null) throw new SyntaxError('private body');
      return body;
    } };
  } });
}

test('empty searches are successful, distinct from filtered hits and invalid payloads', async () => {
  const empty = { results: [] };
  const filtered = { results: [{ url: 'https://' }] };
  assert.deepEqual((await replay('exa', empty)).noResults, { exa: 'empty' });
  for (const provider of ['auto', 'both']) {
    const output = await replay(provider, empty, filtered);
    assert.deepEqual(output.results, []);
    assert.deepEqual(output.noResults, { exa: 'empty', tavily: 'filtered' });
    const partial = await replay(provider, empty, 503);
    assert.deepEqual(partial.noResults, { exa: 'empty' });
    assert.equal((partial.errors ?? partial.priorErrors)[0].status, 503);
    await assert.rejects(replay(provider, 429, 503), /All configured/);
  }
  for (const body of [null, { error: 'private body' }]) {
    await assert.rejects(replay('exa', body), /^Error: exa search returned invalid response$/);
    const recovered = await replay('auto', body, { results: [{ url: 'https://example.org/' }] });
    assert.equal(recovered.priorErrors[0].reason, 'invalid_response');
  }
  const fallback = await replay('auto', filtered, { results: [{ url: 'https://example.org/' }] });
  assert.equal(fallback.fallback, true);
  assert.deepEqual(fallback.noResults, { exa: 'filtered' });
  assert.deepEqual(fallback.priorErrors, []);
});

test('deduplicate tracking variants without dropping versions, routes or useful text', async () => {
  const url = 'https://example.org/doc?ref=v1';
  const first = { results: [{ url }, { url: url + '&utm_medium=link', content: 'Passage' },
    { url: url + '#/details' }, { url: url + '&source=code' }] };
  const other = { results: [{ url: 'https://example.org/doc?ref=v2' }] };
  for (const provider of ['exa', 'both']) {
    const output = await replay(provider, first, other);
    assert.equal(output.results.length, provider === 'exa' ? 3 : 4);
    assert.equal(output.results[0].snippet, 'Passage');
    assert.equal(output.results[0].url, url);
  }
});

function ok(...results) {
  return { ok: true, status: 200, json: async () => ({ results }) };
}

test('default starts both searches before either resolves, then counts distinct sources', async () => {
  const calls = [];
  const pending = [];
  const output = searchWeb('site:example.org topic', {
    keenableKey: 'demo', exaKey: 'second', tavilyKey: 'third',
    fetchImpl: (url, opts) => new Promise(resolve => {
      calls.push({ url, ...opts, body: JSON.parse(opts.body) });
      pending.push(resolve);
    }),
  });
  assert.equal(calls.length, 2);
  assert.equal(calls[0].url, 'https://api.keenable.ai/v1/search');
  assert.equal(calls[0].headers['x-api-key'], 'demo');
  assert.equal(calls[0].redirect, 'error');
  assert.equal(calls[0].body.exclude_domains.length, 2);
  assert.equal(calls[0].body.site, 'example.org');
  assert.equal(calls[0].body.query, 'topic');
  assert.deepEqual(calls[1].body.includeDomains, ['example.org']);
  const shared = { url: 'https://example.org/a', snippet: 'hello', published_at: '2026-01-02' };
  pending[0](ok(shared, { url: 'https://example.org/p/1' }));
  pending[1](ok(shared, { url: 'https://sub.example.org/b' }, { url: 'https://notexample.org/' }));
  const data = await output;
  assert.equal(data.results.length, 3);
  assert.equal(data.results[0].snippet, 'hello');
  assert.equal(data.results[0].publishedDate, '2026-01-02');
  assert.equal(data.results[1].pageType, 'detail');
  assert.deepEqual(data.results[0].providers, ['keenable', 'exa']);
  assert.deepEqual(data.stats.map(s => s.unique), [1, 1]);
  assert.equal(data.fallback, false);
});

test('supplement sparse or collection-only results once, even with partial failure', async () => {
  const calls = [];
  const data = await searchWeb('topic', { exaKey: 'demo', tavilyKey: 'demo', site: 'example.org',
    fetchImpl: async (url, opts) => {
      calls.push({ url, ...opts });
      if (url.endsWith('/public')) return ok(...[1,2,3].map(i => ({ url: 'https://example.org/search?q=' + i })));
      if (url.includes('exa.ai')) return { ok: false, status: 429, json: async () => ({}) };
      return ok({ url: 'https://example.org/user/profile/abc' });
    } });
  assert.equal(calls[0].headers['x-keenable-title'], 'web-access');
  assert.equal(calls[0].headers['x-api-key'], undefined);
  assert.deepEqual(JSON.parse(calls[2].body).include_domains, ['example.org']);
  assert.equal(data.fallback, true);
  assert.equal(data.errors[0].status, 429);
  assert.equal(data.results.at(-1).pageType, 'profile');
  assert.equal(data.stats.length, 3);
});

test('deep fans out once and explicit provider stays isolated', async () => {
  const options = { exaKey: 'test', tavilyKey: 'test', fetchImpl: async () => ok() };
  const data = await searchWeb('topic', { ...options, provider: 'deep' });
  assert.deepEqual(data.stats.map(s => s.provider), ['keenable', 'exa', 'tavily']);
  const single = await searchWeb('topic', { ...options, provider: 'keenable' });
  assert.equal(single.stats.length, 1);
  await assert.rejects(searchWeb('topic', { provider: 'keenable', keenableKey: 'secret',
    fetchImpl: async () => { throw new Error('secret'); } }), /^Error: keenable search request failed$/);
});

test('rejects direct fetch inputs while allowing summary-only searches for restricted sites', async () => {
  let calls = 0;
  for (const query of ['https://example.org/a', 'site:example.org/docs', 'example.org/foo']) {
    await assert.rejects(searchWeb(query, { fetchImpl: async () => { calls++; return ok(); } }));
  }
  assert.equal(calls, 0);
  for (const site of ['linux.do', 'wearesellers.com']) {
    const output = await searchWeb('topic', { site, provider: 'keenable',
      fetchImpl: async () => ({ ok: true, status: 200, json: async () => ({
        results: [result('Candidate', `https://${site}/post/1`, { snippet: 'Search summary' })],
      }) }) });
    assert.equal(output.results.length, 1);
    assert.equal(new URL(output.results[0].url).hostname, site);
    assert.equal(output.results[0].snippet, 'Search summary');
  }
});
