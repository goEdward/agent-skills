import { hostnameIsPrivate } from '../url-safety.mjs';

export function isBlockedXiaohongshuHost(hostname) {
  const host = String(hostname || '').toLowerCase().replace(/\.+$/, '');
  return (
    host === 'xiaohongshu.com' ||
    host.endsWith('.xiaohongshu.com') ||
    host === 'xhslink.com' ||
    host.endsWith('.xhslink.com')
  );
}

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
  if (isBlockedXiaohongshuHost(parsed.hostname)) {
    const err = new Error(
      'Blocked by hard policy: 小红书（xiaohongshu.com / xhslink.com）禁止任何抓取或浏览器访问，仅可使用公开搜索摘要。'
    );
    err.code = 'XHS_BLOCKED';
    throw err;
  }
  const host = parsed.hostname.toLowerCase().replace(/\.+$/, '');
  const under = domain => host === domain || host.endsWith('.' + domain);
  if (parsed.username || parsed.password) throw new Error('Embedded credentials rejected');
  let pathname;
  try { pathname = decodeURIComponent(parsed.pathname); } catch { throw Error('Invalid URL encoding'); }
  if (under('wearesellers.com') || under('linux.do') ||
      (under('reddit.com') && /\.json(?:\/|$)/i.test(pathname))) {
    throw Object.assign(Error('Use site-specific browser workflow for ' + host), { code: 'SITE_POLICY' });
  }
  if (!allowPrivate && hostnameIsPrivate(parsed.hostname)) {
    const err = new Error(`Blocked private or local host: ${parsed.hostname}`);
    err.code = 'PRIVATE_HOST_BLOCKED';
    throw err;
  }
  return parsed;
}
