#!/usr/bin/env node

import { isDirectRun, readConfigPreference } from './user-data.mjs';

const PROVIDERS = ['exa', 'tavily'];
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
  const snippet = item.content || item.text || item.summary || highlights || '';
  return {
    title: String(item.title || url).slice(0, 500),
    url,
    snippet: String(snippet).replace(/\s+/g, ' ').trim().slice(0, 1800),
    publishedDate: item.publishedDate || item.published_date || null,
    provider,
  };
}

export function normalizeSearchResponse(provider, body, maxResults = 5) {
  const items = Array.isArray(body?.results) ? body.results : [];
  return items.slice(0, maxResults).map(item => cleanResult(item, provider)).filter(Boolean);
}

async function request(provider, query, key, { fetchImpl = fetch, timeoutMs = DEFAULT_TIMEOUT_MS, maxResults = 5 } = {}) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  const url = provider === 'exa' ? 'https://api.exa.ai/search' : 'https://api.tavily.com/search';
  const headers = { 'content-type': 'application/json' };
  let body;
  if (provider === 'exa') {
    headers['x-api-key'] = key;
    body = { query, type: 'fast', numResults: maxResults, contents: { highlights: true } };
  } else {
    headers.authorization = `Bearer ${key}`;
    body = { query, topic: 'general', search_depth: 'basic', max_results: maxResults,
      include_answer: false, include_raw_content: false };
  }
  try {
    const response = await fetchImpl(url, { method: 'POST', headers, body: JSON.stringify(body), signal: controller.signal });
    let payload;
    try { payload = await response.json(); } catch (error) {
      if (error?.name === 'AbortError') throw error;
    }
    if (!response.ok) throw responseError(provider, response);
    if (!Array.isArray(payload?.results)) {
      throw Object.assign(new Error(`${provider} search returned invalid response`),
        { status: response.status, reason: 'invalid_response' });
    }
    const results = normalizeSearchResponse(provider, payload, maxResults);
    return { results, rawCount: payload.results.length };
  } catch (error) {
    if (error?.name === 'AbortError') {
      const timeout = new Error(`${provider} search timed out after ${timeoutMs} ms`);
      timeout.provider = provider;
      timeout.status = 0;
      throw timeout;
    }
    throw error;
  } finally {
    clearTimeout(timer);
  }
}

export async function searchWeb(query, {
  provider = 'auto', exaKey = '', tavilyKey = '', fetchImpl = fetch,
  timeoutMs = DEFAULT_TIMEOUT_MS, maxResults = 5,
} = {}) {
  if (typeof query !== 'string' || !query.trim()) throw new Error('Search query must be a non-empty string');
  if (query.length > 1000) throw new Error('Search query exceeds 1000 characters');
  if (!['auto', 'both', ...PROVIDERS].includes(provider)) throw new Error('Provider must be auto, both, exa, or tavily');
  const keys = { exa: exaKey.trim(), tavily: tavilyKey.trim() };
  const parallel = provider === 'both';
  const order = parallel || provider === 'auto' ? PROVIDERS : [provider];
  const available = order.filter(name => keys[name]);
  if (parallel && available.length !== PROVIDERS.length) {
    throw new Error(`Parallel search needs configured providers: ${order.filter(name => !keys[name]).join(', ')}`);
  }
  if (!available.length) throw new Error('No search API key configured. Set EXA_API_KEY or TAVILY_API_KEY in ~/.web-access/config.env');

  const run = async name => {
    try {
      return { provider: name, ...await request(name, query.trim(), keys[name], { fetchImpl, timeoutMs, maxResults }) };
    } catch (error) {
      if (!parallel && provider !== 'auto') throw error;
      return { provider: name, status: error?.status || 0, ...(error?.reason === 'invalid_response' && { reason: 'invalid_response' }) };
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
  const errors = attempts.filter(a => !a.results);
  if (errors.length === attempts.length) {
    const summary = errors.map(e => `${e.provider} (${e.reason || e.status || 'network/timeout'})`).join(', ');
    throw Object.assign(new Error(`All configured search providers failed: ${summary}`), { providers: errors });
  }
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
  return {
    provider: parallel ? 'both' : attempts.findLast(a => a.results).provider,
    results: [...byUrl.values()],
    fallback: !parallel && attempts.length > 1,
    ...(parallel ? { errors } : { priorErrors: errors }),
    ...(Object.keys(noResults).length && { noResults }),
  };
}

export function searchConfig(home) {
  const exaKey = readConfigPreference('EXA_API_KEY', home) || '';
  const tavilyKey = readConfigPreference('TAVILY_API_KEY', home) || '';
  const preference = readConfigPreference('WEB_ACCESS_SEARCH_PROVIDER', home) || 'exa';
  if (!['exa', 'tavily', 'auto'].includes(preference)) throw new Error('Invalid WEB_ACCESS_SEARCH_PROVIDER. Use exa, tavily, or auto');
  return { exaKey, tavilyKey, preference };
}

async function main() {
  let input = '';
  for await (const chunk of process.stdin) input += chunk;
  const requestBody = JSON.parse(input);
  const config = searchConfig();
  const provider = requestBody.provider || config.preference;
  const result = await searchWeb(requestBody.query, { provider, exaKey: config.exaKey, tavilyKey: config.tavilyKey });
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
