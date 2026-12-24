import { hostnameIsPrivate, navigationBlockCode } from '../url-safety.mjs';

export { isBlockedXiaohongshuHost } from '../url-safety.mjs';
export function validateFetchUrl(raw, { allowPrivate = false } = {}) {
  let parsed;
  try {
    parsed = new URL(String(raw));
  } catch {
    throw new Error(`Invalid URL`);
  }
  if (!['http:', 'https:'].includes(parsed.protocol)) {
    throw new Error(`Unsupported protocol: ${parsed.protocol}`);
  }
  const code = navigationBlockCode(parsed.href);
  if (code) {
    const message = code === 'XHS_BLOCKED' ? '小红书仅可使用公开搜索摘要'
      : code === 'X_BLOCKED' ? 'X/Twitter: public search snippets only' : 'Blocked navigation URL';
    throw Object.assign(Error(message), { code });
  }
  const host = parsed.hostname.toLowerCase().replace(/\.+$/, '');
  const under = (domain) => host === domain || host.endsWith('.' + domain);
  if (parsed.username || parsed.password) throw new Error('Embedded credentials rejected');
  let pathname;
  try {
    pathname = decodeURIComponent(parsed.pathname);
  } catch {
    throw Error('Invalid URL encoding');
  }
  if (host === 'r.jina.ai') {
    const target = decodeURIComponent(parsed.pathname.slice(1));
    if (URL.parse(target)?.hostname === host) throw Error('Nested reader URL');
    validateFetchUrl(target);
  }
  if (
    under('wearesellers.com') ||
    under('linux.do') ||
    (under('reddit.com') && /\.json(?:\/|$)/i.test(pathname))
  ) {
    throw Object.assign(Error('Use site-specific browser workflow for ' + host), { code: 'SITE_POLICY' });
  }
  if (!allowPrivate && hostnameIsPrivate(parsed.hostname)) {
    const err = new Error(`Blocked private or local host: ${parsed.hostname}`);
    err.code = 'PRIVATE_HOST_BLOCKED';
    throw err;
  }
  return parsed;
}
