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

const WIN_RETRYABLE_CODES = new Set(['EPERM', 'EACCES', 'EBUSY']);
const SLEEP_BUFFER = new Int32Array(new SharedArrayBuffer(4));

function sleepSync(ms) {
  Atomics.wait(SLEEP_BUFFER, 0, 0, ms);
}

function runWithWinRetry(fn, maxAttempts = 12) {
  const canRetry = process.platform === 'win32';
  for (let attempt = 1; ; attempt++) {
    try {
      return fn();
    } catch (err) {
      if (!canRetry || attempt >= maxAttempts || !WIN_RETRYABLE_CODES.has(err?.code)) {
        throw err;
      }
      sleepSync(Math.min(2 * attempt, 20) + Math.floor(Math.random() * 4));
    }
  }
}

export function readCache(file, ttlMs, refresh = false) {
  try {
    const { stat, raw } = runWithWinRetry(() => {
      const stat = fs.lstatSync(file);
      if (!stat.isFile()) return { stat, raw: null };
      return { stat, raw: fs.readFileSync(file, 'utf8') };
    });
    if (raw === null) return null;
    const record = JSON.parse(raw);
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
  const temp = file + '.' + crypto.randomUUID() + '.tmp';
  try {
    if (runWithWinRetry(() => fs.lstatSync(file, { throwIfNoEntry: false })?.isFile() === false)) {
      return false;
    }
    const data = {
      webAccessCache: 2,
      expiresAt: Date.now() + Math.min(ttlMs, DEFAULT_CACHE_TTL_MS),
      ...payload,
    };
    fs.writeFileSync(temp, JSON.stringify(data), { encoding: 'utf8', mode: 0o600, flag: 'wx' });
    runWithWinRetry(() => {
      if (fs.lstatSync(file, { throwIfNoEntry: false })?.isFile() === false) {
        const err = new Error('cache target is not a regular file');
        err.code = 'EISDIR';
        throw err;
      }
      fs.renameSync(temp, file);
    });
    return true;
  } catch (err) {
    if (err.code !== 'EEXIST') {
      try { fs.unlinkSync(temp); } catch { /* nothing to clean up */ }
    }
    return false;
  }
}
