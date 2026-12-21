import crypto from 'node:crypto';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { classifyUrlForJina } from '../url-safety.mjs';
export const DEFAULT_CACHE_TTL_MS = 7200000;
export function defaultCacheDir() {
  return path.join(os.tmpdir(), 'web-access-cache');
}

export function cachePathFor(url, cacheDir) {
  const hash = crypto
    .createHash('sha256')
    .update('structured-v3:' + url)
    .digest('hex')
    .slice(0, 20);
  return path.join(cacheDir, `${hash}.v2.json`);
}

export function prepareCache(dir) {
  try {
    fs.mkdirSync(dir, { recursive: true, mode: 0o700 });
    const stat = fs.lstatSync(dir);
    if (!stat.isDirectory() || (process.getuid && stat.uid !== process.getuid())) return false;
    for (const name of fs.readdirSync(dir)) {
      if (!/^[a-f0-9]{20}(?:\.v2)?\.json$/.test(name)) continue;
      const file = path.join(dir, name);
      try {
        const info = fs.lstatSync(file);
        if (!info.isFile()) continue;
        const expired = Date.now() - info.mtimeMs >= DEFAULT_CACHE_TTL_MS;

        // Only remove our records. Retire pre-privacy-format entries on first use.
        const prefix = Buffer.alloc(72);
        const fd = fs.openSync(file, 'r');
        try {
          fs.readSync(fd, prefix);
        } finally {
          fs.closeSync(fd);
        }
        if (prefix.toString().startsWith('{"webAccessCache":2,')) {
          const deadline = prefix.toString().match(/"expiresAt":(\d+)/);
          if (expired || (deadline && Date.now() >= Number(deadline[1]))) fs.unlinkSync(file);
        } else if (prefix.toString().startsWith('{"url":')) {
          const old = JSON.parse(fs.readFileSync(file, 'utf8'));
          if (old.fetchedAt && Array.isArray(old.lines) && old.status) fs.unlinkSync(file);
        }
      } catch {
        /* concurrent eviction */
      }
    }
    return true;
  } catch {
    return false;
  }
}

export function readCache(file, ttlMs, refresh = false) {
  try {
    const stat = fs.lstatSync(file);
    if (!stat.isFile()) return null;
    const record = JSON.parse(fs.readFileSync(file, 'utf8'));
    if (record.webAccessCache !== 2 || !classifyUrlForJina(record.url).ok) return null;
    if (refresh || Date.now() - stat.mtimeMs >= ttlMs || Date.now() >= record.expiresAt) {
      fs.unlinkSync(file);
      return null;
    }
    return record;
  } catch {
    return null;
  }
}

export function writeCache(file, payload, ttlMs) {
  try {
    const data = {
      webAccessCache: 2,
      expiresAt: Date.now() + Math.min(ttlMs, DEFAULT_CACHE_TTL_MS),
      ...payload,
    };
    fs.writeFileSync(file, JSON.stringify(data), { encoding: 'utf8', mode: 0o600, flag: 'wx' });
    return true;
  } catch (err) {
    if (err?.code === 'EEXIST') {
      try {
        if (fs.lstatSync(file).isFile()) {
          fs.unlinkSync(file);
          const data = {
            webAccessCache: 2,
            expiresAt: Date.now() + Math.min(ttlMs, DEFAULT_CACHE_TTL_MS),
            ...payload,
          };
          fs.writeFileSync(file, JSON.stringify(data), { encoding: 'utf8', mode: 0o600, flag: 'wx' });
          return true;
        }
      } catch {
        return false;
      }
    }
    return false;
  }
}
