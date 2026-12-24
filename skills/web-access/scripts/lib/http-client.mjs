import { setTimeout as delay } from 'node:timers/promises';
import { classifyUrlForJina, redactUrl } from '../url-safety.mjs';
import { validateFetchUrl } from './site-policy.mjs';
import { DEFAULT_CACHE_TTL_MS } from './cache.mjs';
export const DEFAULT_TIMEOUT_MS = 15000;
const MAX_REDIRECTS = 5;
const USER_AGENT =
  'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/136.0.0.0 Safari/537.36';

export const REDIRECT_BROKERS = new Set(['vertexaisearch.cloud.google.com', 't.co', 'bit.ly', 'tinyurl.com', 'goo.gl', 'lnkd.in']);

function publicHeaders(headers) {
  const normalized = new Headers(headers);
  for (const key of normalized.keys())
    if (!['user-agent', 'accept', 'accept-language', 'accept-encoding', 'cache-control', 'pragma'].includes(key))
      throw Error('Unsupported request header');
  return Object.fromEntries(normalized);
}

async function checkedFetch(url, init, blocked) {
  const host = new URL(url).hostname.toLowerCase().replace(/\.+$/, '');
  if (blocked?.has(host)) throw Error('Skipped after access restriction');
  const res = await fetch(url, init);
  if ([401, 403, 429].includes(res.status)) blocked?.add(host);
  return res;
}

export async function safeFetch(rawUrl, options = {}) {
  let {
    timeoutMs = DEFAULT_TIMEOUT_MS,
    allowPrivate = false,
    headers = {},
    maxBytes = 8 * 1024 * 1024,
    retries = 1,
    maxRedirects = MAX_REDIRECTS,
  } = options;

  if (
    !Number.isSafeInteger(timeoutMs) ||
    timeoutMs < 1 ||
    timeoutMs > 300000 ||
    !Number.isSafeInteger(maxBytes) ||
    maxBytes < 1 ||
    maxBytes > 64 * 1024 * 1024 ||
    ![0, 1, 2].includes(retries)
  )
    throw Error('Invalid request limits');
  const signal = AbortSignal.timeout(timeoutMs);
  let current = validateFetchUrl(rawUrl, { allowPrivate }).href;
  headers = publicHeaders(headers);
  let cacheable = !Object.keys(headers).length;
  let maxAgeMs = DEFAULT_CACHE_TTL_MS;
  for (let hop = 0; hop <= maxRedirects; hop++) {
    const request = () =>
      checkedFetch(current, {
        method: 'GET',
        redirect: 'manual',
        signal,
        headers: {
          'User-Agent': USER_AGENT,
          Accept: 'text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8',
          'Accept-Language': 'zh-CN,zh;q=0.9,en;q=0.8',
          ...headers,
        },
      }, options.blockedHosts);
    let res = await request();
    while (retries > 0 && [502, 504].includes(res.status) && !res.headers.has('retry-after')) {
      await res.body?.cancel();
      retries--;
      await delay(250, undefined, { signal });
      res = await request();
    }

    const control = res.headers.get('cache-control') || '';
    const age = control.match(/(?:^|,)\s*max-age\s*=\s*"?(\d+)/i);
    if (age) maxAgeMs = Math.min(maxAgeMs, (Number(age[1]) - Number(res.headers.get('age') || 0)) * 1000);
    else if (res.headers.has('expires')) {
      const remaining = Date.parse(res.headers.get('expires')) - Date.now();
      maxAgeMs = Math.min(maxAgeMs, remaining || 0);
    }
    cacheable &&=
      maxAgeMs > 0 &&
      !res.headers.has('vary') &&
      classifyUrlForJina(current).ok &&
      !res.headers.has('set-cookie') &&
      !/no-store|private|no-cache/i.test(control);
    if (res.status >= 300 && res.status < 400 && res.headers.get('location')) {
      const nextUrl = new URL(res.headers.get('location'), current).href;
      await res.body?.cancel();
      current = validateFetchUrl(nextUrl, { allowPrivate }).href;
      continue;
    }

    const partial = res.status === 206 || res.headers.has('content-range');
    if (partial || [401,403,429].includes(res.status)) {
      try { await res.body?.cancel(); } catch {}
      return { cacheable: false, ok: false, status: res.status, url: current, body: '', partial };
    }
    const body = await readText(res, maxBytes, signal);
    return {
      cacheable,
      maxAgeMs,
      ok: res.ok,
      status: res.status,
      url: current,
      contentType: res.headers.get('content-type') || '',
      body,
    };
  }
  throw new Error(`Too many redirects (>${maxRedirects}) for ${redactUrl(rawUrl)}`);
}

export async function safeResolveUrl(rawUrl, options = {}) {
  const headers = publicHeaders(options.headers);
  const { timeoutMs = 8000, allowPrivate = false, maxRedirects = MAX_REDIRECTS } = options;
  if (!Number.isSafeInteger(timeoutMs) || timeoutMs < 1 || timeoutMs > 60000) throw Error('Invalid request limits');
  const signal = AbortSignal.timeout(timeoutMs);
  let current = validateFetchUrl(rawUrl, { allowPrivate }).href;
  let lastStatus = 0;
  for (let hop = 0; hop <= maxRedirects; hop++) {
    let res = await checkedFetch(current, {
      method: 'HEAD',
      redirect: 'manual',
      signal,
      headers: { 'User-Agent': USER_AGENT, ...headers },
    }, options.blockedHosts);
    if ([405, 501].includes(res.status)) {
      await res.body?.cancel();
      res = await checkedFetch(current, {
        method: 'GET',
        redirect: 'manual',
        signal,
        headers: {
          'User-Agent': USER_AGENT,
          Accept: 'text/html,application/xhtml+xml,*/*;q=0.8',
          ...headers,
        },
      }, options.blockedHosts);
    }
    lastStatus = res.status;
    const loc = res.headers.get('location');
    await res.body?.cancel();
    if (res.status >= 300 && res.status < 400 && loc) {
      const nextUrl = new URL(loc, current).href;
      current = validateFetchUrl(nextUrl, { allowPrivate }).href;
      continue;
    }
    if (REDIRECT_BROKERS.has(new URL(current).hostname.toLowerCase()))
      return { ok: false, status: lastStatus, issue: res.ok ? 'unresolved_broker' : 'http_' + lastStatus, hops: hop };
    return { ok: res.ok, status: lastStatus, url: redactUrl(current), hops: hop };
  }
  throw new Error(`Too many redirects (>${maxRedirects}) for ${redactUrl(rawUrl)}`);
}

export function decodeBytes(bytes, type = 'text/html') {
  const charset = /charset\s*=\s*["']?([\w.-]+)/i;
  const label =
    type.match(charset)?.[1] ||
    (/html/i.test(type) &&
      bytes
        .subarray(0, 4096)
        .toString('latin1')
        .match(/<meta\s[^>]*?charset\s*=\s*["']?([\w.-]+)/i)?.[1]);
  try {
    return new TextDecoder(label || 'utf-8').decode(bytes);
  } catch {
    return new TextDecoder('utf-8').decode(bytes);
  }
}

async function readText(res, maxBytes, signal) {
  const type = res.headers.get('content-type') || '';
  if (
    Number(res.headers.get('content-length')) > maxBytes ||
    (type && !/^(text\/|application\/(?:[\w.-]+\+)?(?:json|xml|javascript|xhtml\+xml)\b)/i.test(type))
  ) {
    await res.body?.cancel();
    throw Error('Unsupported binary response or size limit exceeded');
  }
  const chunks = [];
  let length = 0;
  if (res.body)
    for await (const chunk of res.body) {
      signal.throwIfAborted();
      length += chunk.byteLength;
      if (length > maxBytes) throw Error('Response exceeds byte limit');
      chunks.push(chunk);
    }
  const data = Buffer.concat(chunks, length);
  if (!type && data.subarray(0, 512).includes(0)) throw Error('Binary response');
  return decodeBytes(data, type || 'text/html');
}
