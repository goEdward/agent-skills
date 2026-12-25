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
  if (!url || !/^https?:\/\//i.test(url)) return null;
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
    try { payload = await response.json(); } catch { payload = {}; }
    if (!response.ok) throw responseError(provider, response);
    return normalizeSearchResponse(provider, payload, maxResults);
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
  if (provider === 'both') {
    const missing = PROVIDERS.filter(name => !keys[name]);
    if (missing.length) throw new Error(`Parallel search needs configured providers: ${missing.join(', ')}`);
    const settled = await Promise.allSettled(PROVIDERS.map(name =>
      request(name, query.trim(), keys[name], { fetchImpl, timeoutMs, maxResults })));
    const errors = settled.flatMap((item, index) => item.status === 'rejected'
      ? [{ provider: PROVIDERS[index], status: item.reason?.status || 0 }] : []);
    const rawResults = settled.flatMap(item => item.status === 'fulfilled' ? item.value : []);
    const byUrl = new Map();
    for (const item of rawResults) {
      let key;
      try {
        const parsed = new URL(item.url);
        parsed.hash = '';
        for (const param of [...parsed.searchParams.keys()]) if (/^(utm_|ref$|source$)/i.test(param)) parsed.searchParams.delete(param);
        key = parsed.toString().replace(/\/$/, '');
      } catch { key = item.url; }
      const existing = byUrl.get(key);
      if (!existing) byUrl.set(key, { ...item, providers: [item.provider] });
      else {
        if (!existing.snippet && item.snippet) existing.snippet = item.snippet;
        if (!existing.providers.includes(item.provider)) existing.providers.push(item.provider);
      }
    }
    if (!byUrl.size && errors.length) {
      const combined = new Error(`All configured search providers failed: ${errors.map(e => `${e.provider} (${e.status || 'network/timeout'})`).join(', ')}`);
      combined.providers = errors;
      throw combined;
    }
    return { provider: 'both', results: [...byUrl.values()], fallback: false, errors };
  }
  const order = provider === 'auto' ? ['exa', 'tavily'] : [provider];
  const available = order.filter(name => keys[name]);
  if (!available.length) throw new Error('No search API key configured. Set EXA_API_KEY or TAVILY_API_KEY in ~/.web-access/config.env');

  const errors = [];
  for (const name of available) {
    try {
      const results = await request(name, query.trim(), keys[name], { fetchImpl, timeoutMs, maxResults });
      if (!results.length) throw Object.assign(new Error(`${name} search returned no results`), { provider: name, status: 200 });
      return { provider: name, results, fallback: errors.length > 0,
        priorErrors: errors.map(error => ({ provider: error.provider, status: error.status || 0 })) };
    } catch (error) {
      errors.push(error);
      if (provider !== 'auto') throw error;
    }
  }
  const summary = errors.map(error => `${error.provider} (${error.status || 'network/timeout'})`).join(', ');
  const combined = new Error(`All configured search providers failed: ${summary}`);
  combined.providers = errors.map(error => ({ provider: error.provider, status: error.status || 0 }));
  throw combined;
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
    process.stderr.write(JSON.stringify(safe) + '\n');
    process.exitCode = 1;
  });
}
