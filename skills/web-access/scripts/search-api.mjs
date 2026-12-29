#!/usr/bin/env node

import { isDirectRun, readConfigPreference } from './user-data.mjs';

const LEGACY = ['exa', 'tavily'];
const PROVIDERS = ['keenable', ...LEGACY];
const SUMMARY_ONLY_SITES = ['wearesellers.com', 'linux.do'];
const MODES = ['parallel', 'deep', 'both', 'auto', ...PROVIDERS];
const DEFAULT_TIMEOUT_MS = 12000;

function responseError(provider, response) {
  const error = new Error(`${provider} search failed with HTTP ${response.status}`);
  error.status = response.status;
  error.provider = provider;
  return error;
}

function cleanResult(item, provider) {
  const url = typeof item?.url === 'string' ? item.url : '';
  if (!/^https?:\/\//i.test(url) || !URL.canParse(url)) return null;
  const highlights = Array.isArray(item.highlights) ? item.highlights.join(' ') : '';
  const snippet = item.snippet || item.content || item.text || item.summary || highlights || '';
  return {
    title: String(item.title || url).slice(0, 500),
    url,
    snippet: String(snippet).replace(/\s+/g, ' ').trim().slice(0, 1800),
    publishedDate: item.publishedDate || item.published_date || item.published_at || null,
    provider,
  };
}

export function normalizeSearchResponse(provider, body, maxResults = 5) {
  const items = Array.isArray(body?.results) ? body.results : [];
  return items.slice(0, maxResults).map(item => cleanResult(item, provider)).filter(Boolean);
}

async function request(provider, query, key, { site, fetchImpl = fetch, timeoutMs = DEFAULT_TIMEOUT_MS, maxResults = 5 } = {}) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  const url = {
    keenable: 'https://api.keenable.ai/v1/search' + (key ? '' : '/public'),
    exa: 'https://api.exa.ai/search',
    tavily: 'https://api.tavily.com/search',
  }[provider];
  const headers = { 'content-type': 'application/json' };
  let body;
  if (provider === 'keenable') {
    if (key) headers['x-api-key'] = key;
    else headers['x-keenable-title'] = 'web-access';
    // A nonempty exclusion list keeps URL-like queries in search mode.
    body = {
      query,
      max_results: maxResults,
      disable_cards: true,
      exclude_domains: SUMMARY_ONLY_SITES.filter(domain => !site || !matches(site, domain)),
    };
    if (site) body.site = site;
  } else if (provider === 'exa') {
    headers['x-api-key'] = key;
    body = { query, type: 'fast', numResults: maxResults, contents: { highlights: true } };
    if (site) body.includeDomains = [site];
  } else {
    headers.authorization = `Bearer ${key}`;
    body = { query, topic: 'general', search_depth: 'basic', max_results: maxResults,
      include_answer: false, include_raw_content: false };
    if (site) body.include_domains = [site];
  }
  try {
    const response = await fetchImpl(url, { method: 'POST', redirect: 'error', headers, body: JSON.stringify(body), signal: controller.signal });
    let payload;
    try { payload = await response.json(); } catch (error) {
      if (error?.name === 'AbortError') throw error;
    }
    if (!response.ok) throw responseError(provider, response);
    if (!Array.isArray(payload?.results)) {
      throw Object.assign(new Error(`${provider} search returned invalid response`),
        { status: response.status, reason: 'invalid_response' });
    }
    const results = normalizeSearchResponse(provider, payload, maxResults).filter(item => {
      const host = new URL(item.url).hostname.toLowerCase().replace(/\.$/, '');
      const excluded = SUMMARY_ONLY_SITES.some(domain =>
        matches(host, domain) && (!site || !matches(site, domain)));
      return !excluded && (!site || matches(host, site));
    });
    return { results, rawCount: payload.results.length };
  } catch (error) {
    if (error?.name === 'AbortError') {
      const timeout = new Error(`${provider} search timed out after ${timeoutMs} ms`);
      timeout.provider = provider;
      timeout.status = 0;
      throw timeout;
    }
    if (error?.skipped || error?.provider === provider || error?.reason === 'invalid_response') throw error;
    throw new Error(provider + ' search request failed');
  } finally {
    clearTimeout(timer);
  }
}

function matches(host, domain) {
  return host === domain || host.endsWith('.' + domain);
}

function pageType(url) {
  const { hostname, pathname, searchParams } = new URL(url);
  if (hostname === 'mp.weixin.qq.com' && /^\/s(?:\/|$)/.test(pathname)) return 'detail';
  if (/^\/(?:search|discover|popular|market|ideas|tags|s)(?:\/|$)/i.test(pathname)) return 'collection';
  if (/^\/(?:(?:user\/profile|in)\/[^/]+|personal|@[^/]+)\/?$/i.test(pathname)) return 'profile';
  if (/\/(?:dp|listing|product-detail|itm|ip|pdp|video|videos|reel|status|posts|comments|explore|pin|firm|p|s|company)\/[^/]+/i.test(pathname)
      || (pathname === '/item' && searchParams.has('id'))) return 'detail';
  return 'unknown';
}

function merge(attempts, parallel) {
  const noResults = {};
  const byUrl = new Map();
  for (const attempt of attempts) {
    if (!attempt.results) continue;
    if (!attempt.results.length) noResults[attempt.provider] = attempt.rawCount ? 'filtered' : 'empty';
    for (const item of attempt.results) {
      const parsed = new URL(item.url);
      // ref, source and fragments can select different versions or routes.
      for (const param of [...parsed.searchParams.keys()]) if (/^utm_/i.test(param)) parsed.searchParams.delete(param);
      const key = parsed.href;
      const existing = byUrl.get(key);
      if (!existing) byUrl.set(key, parallel ? { ...item, providers: [item.provider] } : item);
      else {
        if (!existing.snippet && item.snippet) existing.snippet = item.snippet;
        if (parallel && !existing.providers.includes(item.provider)) existing.providers.push(item.provider);
      }
    }
  }
  return { noResults, results: [...byUrl.values()] };
}

function validateQuery(query, site, provider) {
  if (typeof query !== 'string' || !query.trim()) throw new Error('Search query must be a non-empty string');
  if (query.length > 1000) throw new Error('Search query exceeds 1000 characters');
  if (!MODES.includes(provider)) throw new Error('Invalid search provider');
  query = query.trim();
  if (typeof site !== 'string') throw new Error('Invalid site');
  site = site.toLowerCase().trim();
  const inline = [...query.matchAll(/(?:^|\s)site:([a-z0-9.-]+)(?=\s|$)/gi)];
  if (!site && inline.length === 1 && !/-site:|\bOR\b|\bNOT\b/i.test(query)) {
    site = inline[0][1].toLowerCase();
    query = query.replace(inline[0][0], '').trim();
    if (!query) throw new Error('Include search keywords');
  }
  if (site && !/^(?:[a-z0-9][a-z0-9-]*\.)+[a-z]{2,}$/.test(site)) throw new Error('Expected a domain for site');
  if (site && /\bsite:/i.test(query)) throw new Error('Use site or inline site filters, not both');
  if (/(?:https?:\/\/|^\/\/)|^(?:site:)?[^\s/]+\.[^\s/]+\/\S*$/i.test(query))
    throw new Error('Use keywords instead of URLs');
  return { query, site, provider };
}

export async function searchWeb(query, options = {}) {
  const { site = '', provider = 'parallel' } = options;
  return execute(validateQuery(query, site, provider), options);
}

async function execute({ query, site, provider }, {
  keenableKey = '', exaKey = '', tavilyKey = '', fetchImpl = fetch,
  timeoutMs = DEFAULT_TIMEOUT_MS, maxResults = 5,
}) {
  const keys = { keenable: keenableKey.trim(), exa: exaKey.trim(), tavily: tavilyKey.trim() };
  const parallel = ['both', 'parallel', 'deep'].includes(provider);
  const order = provider === 'deep' ? PROVIDERS : provider === 'parallel' ? ['keenable', 'exa']
    : parallel || provider === 'auto' ? LEGACY : [provider];
  const available = order.filter(name => name === 'keenable' || keys[name]);
  if (provider === 'both' && available.length !== LEGACY.length)
    throw new Error('Parallel search needs configured providers: ' + order.filter(name => !keys[name]).join(', '));
  if (!available.length) throw new Error('No search API key configured for this selection');

  const run = async name => {
    const start = Date.now();
    try {
      const data = await request(name, query, keys[name], { site, fetchImpl, timeoutMs, maxResults });
      return { provider: name, ...data, ms: Date.now() - start };
    } catch (error) {
      if (!parallel && provider !== 'auto') throw error;
      return { provider: name, ms: Date.now() - start, status: error?.status || 0,
        ...(error?.skipped && { reason: 'skipped' }),
        ...(error?.reason === 'invalid_response' && { reason: 'invalid_response' }) };
    }
  };
  const attempts = parallel ? await Promise.all(available.map(run)) : [];
  if (!parallel) {
    for (const name of available) {
      const attempt = await run(name);
      attempts.push(attempt);
      if (attempt.results?.length) break;
    }
  }
  let combined = merge(attempts, parallel);
  const supplement = provider === 'parallel' && !!keys.tavily;
  const fallback = supplement && combined.results.filter(r => pageType(r.url) !== 'collection').length < Math.min(3, maxResults);
  if (fallback) {
    attempts.push(await run('tavily'));
    combined = merge(attempts, parallel);
  }
  const errors = attempts.filter(a => !a.results);
  if (errors.length === attempts.length) {
    const summary = errors.map(e => `${e.provider} (${e.reason || e.status || 'network/timeout'})`).join(', ');
    throw Object.assign(new Error(`All configured search providers failed: ${summary}`), { providers: errors });
  }
  const { results, noResults } = combined;
  for (const row of results) row.pageType = pageType(row.url);
  return {
    provider: parallel ? provider : attempts.findLast(a => a.results).provider,
    results,
    fallback: fallback || (!parallel && attempts.length > 1),
    stats: attempts.map(({ provider: name, ms, results: hits }) => ({
      provider: name, ms, count: hits?.length ?? 0,
      unique: results.filter(row => row.provider === name && (row.providers?.length ?? 1) === 1).length,
    })),
    ...(parallel ? { errors } : { priorErrors: errors }),
    ...(Object.keys(noResults).length && { noResults }),
  };
}

export function searchConfig(home) {
  const keenableKey = readConfigPreference('KEENABLE_API_KEY', home) || '';
  const exaKey = readConfigPreference('EXA_API_KEY', home) || '';
  const tavilyKey = readConfigPreference('TAVILY_API_KEY', home) || '';
  const preference = readConfigPreference('WEB_ACCESS_SEARCH_PROVIDER', home) || 'parallel';
  if (!MODES.includes(preference)) throw new Error('Invalid WEB_ACCESS_SEARCH_PROVIDER');
  return { keenableKey, exaKey, tavilyKey, preference };
}

// Only accept search fields from stdin. Credentials and transport stay local.
export async function runSearch(input, config = searchConfig()) {
  if (!input || typeof input !== 'object' || Array.isArray(input)) throw Error('Expected search JSON');
  if (input.site !== undefined && typeof input.site !== 'string') throw Error('Invalid site');
  const provider = input.provider ?? config.preference ?? 'parallel';
  if (!Object.hasOwn(input, 'queries'))
    return searchWeb(input.query, { ...config, provider, site: input.site });

  const { queries, concurrency = 2 } = input;
  if (!Array.isArray(queries) || !queries.length || queries.length > 12 || 'query' in input)
    throw Error('Use queries with 1–12 independent searches');
  if (Object.keys(input).some(key => !['queries', 'site', 'provider', 'concurrency'].includes(key)))
    throw Error('Unexpected batch field');
  if (![1, 2, 3].includes(concurrency)) throw Error('Expected concurrency 1–3');
  const ids = new Map(), jobs = [], order = [];
  // Validate the entire batch before transmitting any query.
  for (const entry of queries) {
    const item = typeof entry === 'string' ? { query: entry } : entry;
    if (!item || typeof item !== 'object' || Object.keys(item).some(k => !['query', 'site'].includes(k)))
      throw Error('Use a string or {query, site} per entry and one provider mode per batch');
    if (item.site !== undefined && typeof item.site !== 'string') throw Error('Invalid site');
    if (input.site !== undefined && item.site !== undefined && item.site !== input.site)
      throw Error('Cannot override the batch site');
    const job = validateQuery(item.query, item.site ?? input.site ?? '', provider);
    const key = JSON.stringify(job);
    if (!ids.has(key)) {
      jobs.push(job);
      ids.set(key, jobs.length);
    }
    order.push(ids.get(key));
  }
  const searches = new Array(jobs.length);
  const pending = jobs.entries();
  const blocked = new Map();
  const send = config.fetchImpl ?? fetch;
  // A denial or quota response suspends only that API for remaining jobs.
  async function fetchImpl(url, options) {
    if (blocked.has(url)) throw Object.assign(Error('Skipped after API refusal'), {
      skipped: true, status: blocked.get(url),
    });
    const response = await send(url, options);
    if ([401, 402, 403, 429].includes(response.status)) blocked.set(url, response.status);
    return response;
  }
  async function worker() {
    for (const [i, job] of pending) {
      const id = i + 1;
      try {
        const data = await execute(job, { ...config, fetchImpl });
        searches[i] = { id, ...data };
      } catch (error) {
        searches[i] = { id, failed: true, results: [], errors: error.providers ??
          [{ provider: job.provider, status: error.status || 0, reason: error.skipped ? 'skipped' : error.reason || 'request_failed' }] };
      }
    }
  }
  await Promise.all(Array.from({ length: Math.min(concurrency, jobs.length) }, worker));
  return { order, searches, failed: searches.filter(s => s.failed).length };
}

async function main() {
  let input = '';
  process.stdin.setEncoding('utf8');
  for await (const chunk of process.stdin) input += chunk;
  let requestBody;
  try { requestBody = JSON.parse(input); } catch { throw new Error('Invalid search JSON'); }
  const config = searchConfig();
  const result = await runSearch(requestBody, config);
  if (result.failed) process.exitCode = 1;
  process.stdout.write(JSON.stringify(result) + '\n');
}

if (isDirectRun(import.meta.url)) {
  main().catch(error => {
    const safe = { error: error.message, providers: error.providers };
    if (error.reason === 'invalid_response') safe.reason = error.reason;
    process.stderr.write(JSON.stringify(safe) + '\n');
    process.exitCode = 1;
  });
}
