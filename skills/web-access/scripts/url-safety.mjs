#!/usr/bin/env node

// URL policy shared by third-party preprocessing and local-history display.
// Keep this module dependency-free so it can run with the required Node.js 22+.

const SENSITIVE_NAME = /(?:^|[_-])(?:token|key|secret|auth|authorization|signature|sig|session(?:id)?|cookie|credential|password|passwd|pwd|jwt|assertion|code|email|mail|phone|mobile)(?:$|[_-])/i;
const SENSITIVE_PATH = /(?:^|[\/_-])(token|key|secret|auth|signature|session|credential|password|login|log-in|signin|sign-in|oauth|sso|authorize|authorization|callback|share|invite|invitation|magic-link)(?:[\/_=:-]|$)/i;
const COMPACT_SENSITIVE_NAMES = new Set([
  'apikey', 'accesskey', 'secretkey', 'privatekey', 'clientsecret', 'authkey',
  'accesstoken', 'refreshtoken', 'idtoken', 'authtoken', 'sessionid', 'sessionkey',
  'authorizationcode', 'verificationcode', 'authcode', 'emailaddress', 'phonenumber',
  'credentials', 'csrf', 'csrftoken', 'xsrf', 'xsrftoken', 'sid',
]);

function sensitiveName(value) {
  const name = String(value).split(/[?/#]/).at(-1).replace(/([a-z0-9])([A-Z])/g, '$1_$2').replace(/[.\[\]]/g, '_');
  return SENSITIVE_NAME.test(name) || COMPACT_SENSITIVE_NAMES.has(name.toLowerCase().replace(/[_-]/g, ''));
}

function sensitiveValue(value) {
  return /[^\s/@]+@[^\s/@]+\.[^\s/@]+/.test(value) ||
    /^eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+$/.test(value);
}

function ipv4IsPrivate(host) {
  const octets = host.split('.').map(Number);
  if (octets.length !== 4 || octets.some(n => !Number.isInteger(n) || n < 0 || n > 255)) return false;
  const [a, b] = octets;
  const value = (((a * 256) + b) * 256 + octets[2]) * 256 + octets[3];
  const inRange = (start, end) => value >= start && value <= end;
  return inRange(0x00000000, 0x00ffffff) || // "this" network / unspecified
    inRange(0x0a000000, 0x0affffff) || // private
    inRange(0x64400000, 0x647fffff) || // shared address space (100.64/10)
    inRange(0x7f000000, 0x7fffffff) || // loopback
    inRange(0xa9fe0000, 0xa9feffff) || // link-local
    inRange(0xac100000, 0xac1fffff) || // private
    inRange(0xc0000000, 0xc00000ff) || // IETF protocol assignments
    inRange(0xc0000200, 0xc00002ff) || // TEST-NET-1
    inRange(0xc0a80000, 0xc0a8ffff) || // private
    inRange(0xc6120000, 0xc613ffff) || // benchmarking
    inRange(0xc6336400, 0xc63364ff) || // TEST-NET-2
    inRange(0xcb007100, 0xcb0071ff) || // TEST-NET-3
    inRange(0xe0000000, 0xffffffff); // multicast / reserved
}

function parseIpv6(host) {
  let value = host.toLowerCase();
  if (!value.includes(':')) return null;

  // URL normalizes IPv4-mapped addresses to hexadecimal, but accepting the
  // dotted form here keeps this helper safe when called directly in tests or
  // by another local module.
  if (value.includes('.')) {
    const separator = value.lastIndexOf(':');
    if (separator < 0) return null;
    const octets = value.slice(separator + 1).split('.').map(Number);
    if (octets.length !== 4 || octets.some(n => !Number.isInteger(n) || n < 0 || n > 255)) return null;
    const high = ((octets[0] << 8) | octets[1]).toString(16);
    const low = ((octets[2] << 8) | octets[3]).toString(16);
    value = `${value.slice(0, separator)}:${high}:${low}`;
  }

  const pieces = value.split('::');
  if (pieces.length > 2) return null;
  const left = pieces[0] ? pieces[0].split(':') : [];
  const right = pieces.length === 2 && pieces[1] ? pieces[1].split(':') : [];
  if (pieces.length === 1 && left.length !== 8) return null;
  if (pieces.length === 2 && left.length + right.length >= 8) return null;

  const groups = pieces.length === 2
    ? [...left, ...Array(8 - left.length - right.length).fill('0'), ...right]
    : left;
  const parsed = groups.map(group => /^[0-9a-f]{1,4}$/.test(group) ? parseInt(group, 16) : NaN);
  return parsed.length === 8 && parsed.every(Number.isInteger) ? parsed : null;
}

function ipv6IsPrivate(groups) {
  if (!groups) return false;
  const first = groups[0];
  const isUnspecified = groups.every(group => group === 0);
  const isLoopback = groups.slice(0, 7).every(group => group === 0) && groups[7] === 1;
  if (isUnspecified || isLoopback) return true;

  // fc00::/7 (ULA), fe80::/10 (link-local), fec0::/10 (deprecated site-local), ff00::/8 (multicast).
  if (
    (first & 0xfe00) === 0xfc00 ||
    (first & 0xffc0) === 0xfe80 ||
    (first & 0xffc0) === 0xfec0 ||
    (first & 0xff00) === 0xff00
  ) return true;

  // 2002::/16 (6to4) and 64:ff9b::/96 (NAT64 well-known prefix) / 64:ff9b:1::/48 (NAT64 local-use).
  if (first === 0x2002) return true;
  if (
    first === 0x0064 &&
    groups[1] === 0xff9b &&
    (groups.slice(2, 6).every(group => group === 0) || groups[2] === 1)
  ) return true;

  // ::/96 deprecated IPv4-compatible IPv6 addresses.
  if (groups.slice(0, 6).every(group => group === 0)) return true;

  // ::ffff:0:0/96 IPv4-mapped IPv6 addresses inherit the IPv4 policy.
  const mapped = groups.slice(0, 5).every(group => group === 0) && groups[5] === 0xffff;
  if (mapped) {
    const octets = [groups[6] >> 8, groups[6] & 0xff, groups[7] >> 8, groups[7] & 0xff];
    return ipv4IsPrivate(octets.join('.'));
  }
  return false;
}

function hostnameIsPrivate(hostname) {
  const host = hostname.replace(/^\[|\]$/g, '').toLowerCase().replace(/\.+$/, '');
  if (!host || host === 'localhost' || /\.(?:localhost|local|internal|lan|home)$/.test(host) || (!host.includes('.') && !host.includes(':'))) return true;
  if (ipv4IsPrivate(host)) return true;
  return ipv6IsPrivate(parseIpv6(host));
}

function parseHttpUrl(raw) {
  let parsed;
  try { parsed = new URL(String(raw)); } catch { return null; }
  if (!['http:', 'https:'].includes(parsed.protocol)) return null;
  return parsed;
}

function decodeFragment(raw) {
  try { return decodeURIComponent(raw); } catch { return null; }
}

function fragmentSegments(raw) {
  return raw.split(/[&;]/);
}

function unsafeEmbedded(value) {
  // Opaque nested destinations cannot be cleared for forwarding from outer names alone.
  for (let depth = 0; depth < 4; depth++) {
    if (sensitiveValue(value) || /[{}]|[\[\]]\s*["']|["']\s*:/i.test(value) || /(?:[a-z][\w+.-]*:)?\/\/|(?:file|data|mailto|javascript):/i.test(value) ||
        value.split(/[?&;#]/).some(pair => pair.includes('=') && sensitiveName(pair.split('=')[0]))) return true;
    if (!/%[0-9a-f]{2}/i.test(value)) return false;
    try { value = decodeURIComponent(value); } catch { return true; }
  }
  return true;
}

function fragmentHasSensitiveName(raw) {
  const decoded = decodeFragment(raw);
  if (decoded === null || unsafeEmbedded(decoded)) return true;
  return fragmentSegments(decoded).some(segment => {
    const separator = segment.search(/[=:]/);
    const name = separator === -1 ? segment : segment.slice(0, separator);
    return sensitiveName(name) || sensitiveValue(separator === -1 ? segment : segment.slice(separator + 1));
  });
}

function redactFragment(raw) {
  if (decodeFragment(raw) === null) return sensitiveName(raw) ? '[REDACTED]' : raw;
  const parts = raw.split(/([&;])/);
  for (let i = 0; i < parts.length; i += 2) {
    const segment = parts[i];
    const separator = segment.search(/[=:]/);
    if (separator !== -1) {
      const name = decodeFragment(segment.slice(0, separator)) || segment.slice(0, separator);
      const value = decodeFragment(segment.slice(separator + 1)) || segment.slice(separator + 1);
      if (sensitiveName(name) || sensitiveValue(value)) parts[i] = `${segment.slice(0, separator)}${segment[separator]}%5BREDACTED%5D`;
    } else if (fragmentHasSensitiveName(segment)) {
      const decoded = decodeFragment(segment) || segment;
      // If the delimiters themselves were percent-encoded (for example
      // access_token%3Dabc), redact the whole component so the value cannot
      // survive in the output.
      parts[i] = /[=:]/.test(decoded) || sensitiveValue(decoded) ? '%5BREDACTED%5D' : `${segment}=%5BREDACTED%5D`;
    }
  }
  return parts.join('');
}

export function classifyUrlForJina(raw) {
  const parsed = parseHttpUrl(raw);
  if (!parsed) return { ok: false, reason: 'invalid_or_unsupported_scheme' };
  if (blockedNavigation(raw) || /(?:^|\.)(?:wearesellers\.com|linux\.do)$/i.test(parsed.hostname.replace(/\.+$/, ''))) return { ok: false, reason: 'site_policy' };
  if (parsed.username || parsed.password) return { ok: false, reason: 'embedded_credentials' };
  if (hostnameIsPrivate(parsed.hostname)) return { ok: false, reason: 'private_or_local_host' };
  for (const [name, value] of parsed.searchParams) {
    if (sensitiveName(name) || sensitiveValue(value) || unsafeEmbedded(value) || unsafeEmbedded(name)) return { ok: false, reason: 'sensitive_query_parameter' };
  }
  const fragment = parsed.hash.slice(1);
  if (fragmentHasSensitiveName(fragment)) return { ok: false, reason: 'sensitive_fragment' };
  let decodedPath = parsed.pathname;
  try { decodedPath = decodeURIComponent(decodedPath); } catch { return { ok: false, reason: 'malformed_encoding' }; }
  if (SENSITIVE_PATH.test(decodedPath) || sensitiveValue(decodedPath) || /%[0-9a-f]{2}/i.test(decodedPath)) return { ok: false, reason: 'sensitive_path' };
  return { ok: true, url: parsed.href };
}

export function redactUrl(raw) {
  const relative = typeof raw === 'string' && /^[/?#]/.test(raw);
  let resolved = raw;
  try { if (relative) resolved = new URL(raw, 'https://relative.invalid/').href; }
  catch { return '[INVALID URL]'; }
  const parsed = parseHttpUrl(resolved);
  if (!parsed) return '[REDACTED]';
  parsed.username = '';
  parsed.password = '';
  const entries = [...parsed.searchParams];
  parsed.search = '';
  for (const [name, value] of entries) {
    parsed.searchParams.append(unsafeEmbedded(name) ? '[REDACTED]' : name, sensitiveName(name) || sensitiveValue(value) || unsafeEmbedded(value) || unsafeEmbedded(name) ? '[REDACTED]' : value);
  }
  const fragment = parsed.hash.slice(1);
  if (fragment && fragmentHasSensitiveName(fragment)) {
    parsed.hash = fragment.split(/([&;])/).map(part => {
      if (/%(?:26|3b|23|3f)/i.test(part) || unsafeEmbedded(part.slice(part.indexOf('=') + 1)) ||
          decodeFragment(part) == null) return '%5BREDACTED%5D';
      return redactFragment(part);
    }).join('');
  }
  let sensitivePath = false;
  parsed.pathname = parsed.pathname.split('/').map(segment => {
    let decoded;
    try { decoded = decodeURIComponent(segment); } catch { return '%5BREDACTED%5D'; }
    sensitivePath ||= /%[0-9a-f]{2}/i.test(decoded) || SENSITIVE_PATH.test(decoded) || sensitiveValue(decoded);
    return sensitivePath && segment ? '%5BREDACTED%5D' : segment;
  }).join('/');
  return relative ? parsed.pathname + parsed.search + parsed.hash : parsed.href;
}

export { hostnameIsPrivate };

export function isBlockedXiaohongshuHost(hostname) {
  const host = String(hostname || '').toLowerCase().replace(/\.+$/, '');
  return (
    host === 'xiaohongshu.com' ||
    host.endsWith('.xiaohongshu.com') ||
    host === 'xhslink.com' ||
    host.endsWith('.xhslink.com')
  );
}

// Shared by explicit CDP navigation and URL-policy checks. Never fetch to classify.
export function navigationBlockCode(raw) {
  let current = String(raw ?? '').trim();
  for (let depth = 0; depth < 6; depth++) {
    if (/^view-source:/i.test(current)) {
      current = current.replace(/^view-source:/i, '').trim();
      if (!current) return 'SITE_POLICY';
      continue;
    }
    const url = URL.parse(current);
    if (!url) return 'SITE_POLICY';
    if (isBlockedXiaohongshuHost(url.hostname)) return 'XHS_BLOCKED';
    const host = url.hostname.toLowerCase().replace(/\.+$/, '');
    if (/(?:^|\.)(?:x\.com|twitter\.com|t\.co)$/.test(host)) return 'X_BLOCKED';
    if (host === 'r.jina.ai') {
      try {
        const inner = decodeURIComponent(url.pathname.slice(1)).trim();
        if (!inner) return 'SITE_POLICY';
        current = inner;
        continue;
      } catch {
        return 'SITE_POLICY';
      }
    }
    return null;
  }
  return 'SITE_POLICY';
}

export function blockedNavigation(raw) {
  return navigationBlockCode(raw) !== null;
}
