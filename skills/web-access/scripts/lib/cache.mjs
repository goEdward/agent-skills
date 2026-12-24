import crypto from 'node:crypto';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { classifyUrlForJina } from '../url-safety.mjs';
export const DEFAULT_CACHE_TTL_MS = 7200000;

const WIN_RETRYABLE_CODES = new Set(['EPERM', 'EACCES', 'EBUSY']);
const SLEEP_BUFFER = new Int32Array(new SharedArrayBuffer(4));
const LOCK_MAX_WAIT_MS = 2500;
const INVALIDATED_FILES = new Map();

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

function lstatChecked(target, maxAttempts = 12) {
  try {
    return { stat: runWithWinRetry(() => fs.lstatSync(target, { throwIfNoEntry: false }), maxAttempts), error: null };
  } catch (err) {
    if (err?.code === 'ENOENT') return { stat: null, error: null };
    return { stat: null, error: err };
  }
}

function safeLstat(target, maxAttempts = 12) {
  return lstatChecked(target, maxAttempts).stat;
}

function statIdentity(stat) {
  if (!stat) return null;
  return {
    ino: stat.ino != null ? String(stat.ino) : null,
    size: Number(stat.size),
    mtimeMs: Number(stat.mtimeMs),
  };
}

function sameIdentity(a, b) {
  if (!a || !b) return false;
  if (a.ino && b.ino && a.ino !== b.ino) return false;
  return a.size === b.size && a.mtimeMs === b.mtimeMs;
}

function unlinkWithWinRetry(target, maxAttempts = 12) {
  try {
    runWithWinRetry(() => {
      const stat = fs.lstatSync(target, { throwIfNoEntry: false });
      if (!stat) return;
      if (!stat.isFile()) {
        const err = new Error('cache target is not a regular file');
        err.code = 'EISDIR';
        throw err;
      }
      fs.unlinkSync(target);
    }, maxAttempts);
    return { ok: true, error: null };
  } catch (err) {
    if (err?.code === 'ENOENT') return { ok: true, error: null };
    return { ok: false, error: err };
  }
}

function rmdirWithWinRetry(target, maxAttempts = 12) {
  try {
    runWithWinRetry(() => {
      const stat = fs.lstatSync(target, { throwIfNoEntry: false });
      if (!stat) return;
      if (stat.isDirectory()) fs.rmdirSync(target);
    }, maxAttempts);
  } catch {
    /* best-effort lock cleanup */
  }
}

function acquireKeyLock(file, { blocking = true } = {}) {
  const lockDir = file + '.lock';
  const startNs = process.hrtime.bigint();
  const owner = path.join(lockDir, `${process.pid}-${crypto.randomUUID()}`);
  for (let attempt = 1; ; attempt++) {
    try {
      fs.mkdirSync(lockDir, { mode: 0o700 });
      // Never infer death from wall-clock age. Unknown owners force a cache bypass.
      try { fs.writeFileSync(owner, '', { flag: 'wx', mode: 0o600 }); }
      catch { rmdirWithWinRetry(lockDir, 6); return null; }
      return () => {
        if (safeLstat(owner)?.isFile() && unlinkWithWinRetry(owner).ok) rmdirWithWinRetry(lockDir, 6);
      };
    } catch (err) {
      if (err?.code === 'EEXIST') {
        if (!blocking) return null;
        const elapsedMs = Number(process.hrtime.bigint() - startNs) / 1e6;
        if (elapsedMs >= LOCK_MAX_WAIT_MS) return null;
        sleepSync(Math.min(attempt, 6) + Math.floor(Math.random() * 3));
        continue;
      }
      if (process.platform === 'win32' && WIN_RETRYABLE_CODES.has(err?.code) && blocking) {
        const elapsedMs = Number(process.hrtime.bigint() - startNs) / 1e6;
        if (elapsedMs < LOCK_MAX_WAIT_MS && attempt < 12) {
          sleepSync(Math.min(2 * attempt, 20) + Math.floor(Math.random() * 4));
          continue;
        }
      }
      return null;
    }
  }
}

function withKeyLock(file, fn, { blocking = true } = {}) {
  const release = acquireKeyLock(file, { blocking });
  if (!release) return { acquired: false, value: undefined };
  try {
    return { acquired: true, value: fn() };
  } finally {
    release();
  }
}

function markerPathFor(file) {
  return file + '.invalidated';
}

function readMarker(file) {
  try {
    const marker = markerPathFor(file);
    const {stat, error} = lstatChecked(marker, 3);
    if (error || (stat && !stat.isFile())) return { unreadable: true };
    if (!stat) return null;
    const parsed = JSON.parse(runWithWinRetry(() => fs.readFileSync(marker, 'utf8'), 3));
    if (parsed?.webAccessCacheInvalidated !== 1) return { unreadable: true };
    return parsed;
  } catch {
    return { unreadable: true };
  }
}

function recordInvalidationFence(file, stat) {
  const resolved = path.resolve(file);
  const fence = {
    webAccessCacheInvalidated: 1,
    cleared: false,
    identity: statIdentity(stat),
    invalidatedAt: Date.now(),
  };
  INVALIDATED_FILES.set(resolved, fence);
  try {
    const marker = markerPathFor(file);
    const existing = safeLstat(marker, 2);
    if (existing && !existing.isFile()) return true;
    runWithWinRetry(
      () => fs.writeFileSync(marker, JSON.stringify(fence), { encoding: 'utf8', mode: 0o600 }),
      6,
    );
  } catch {
    /* in-process fence remains active even if disk marker cannot be written */
  }
  return true;
}

function clearInvalidationFence(file) {
  const resolved = path.resolve(file);
  INVALIDATED_FILES.delete(resolved);
  const marker = markerPathFor(file);
  const existing = safeLstat(marker, 2);
  if (!existing || !existing.isFile()) return;
  const del = unlinkWithWinRetry(marker, 3);
  if (!del.ok) {
    try {
      runWithWinRetry(
        () =>
          fs.writeFileSync(
            marker,
            JSON.stringify({ webAccessCacheInvalidated: 1, cleared: true }),
            { encoding: 'utf8', mode: 0o600 },
          ),
        3,
      );
    } catch {
      /* best-effort marker clear */
    }
  }
}

function isFenced(file, stat) {
  const resolved = path.resolve(file);
  const current = statIdentity(stat);
  const mem = INVALIDATED_FILES.get(resolved);
  if (mem && !mem.cleared) {
    if (!mem.identity || sameIdentity(mem.identity, current)) return true;
    // A newer file with a different identity was published (e.g. by another process).
    INVALIDATED_FILES.delete(resolved);
  }
  const disk = readMarker(file);
  if (disk) {
    if (disk.cleared) {
      INVALIDATED_FILES.delete(resolved);
      return false;
    }
    if (!disk.identity || sameIdentity(disk.identity, current)) return true;
  }
  return false;
}

function writeTempWithWinRetry(file, serialized, maxAttempts = 12) {
  return runWithWinRetry(() => {
    const temp = file + '.' + crypto.randomUUID() + '.tmp';
    try {
      fs.writeFileSync(temp, serialized, { encoding: 'utf8', mode: 0o600, flag: 'wx' });
      return temp;
    } catch (err) {
      if (err?.code !== 'EEXIST') {
        unlinkWithWinRetry(temp, 3);
      }
      throw err;
    }
  }, maxAttempts);
}

function writeTombstoneUnlocked(file) {
  let temp = null;
  try {
    const payload = JSON.stringify({ webAccessCache: 2, expiresAt: 0, invalidated: true });
    temp = writeTempWithWinRetry(file, payload, 6);
    runWithWinRetry(() => {
      if (fs.lstatSync(file, { throwIfNoEntry: false })?.isFile() === false) {
        const err = new Error('cache target is not a regular file');
        err.code = 'EISDIR';
        throw err;
      }
      fs.renameSync(temp, file);
    }, 6);
    temp = null;
    clearInvalidationFence(file);
    return true;
  } catch {
    if (temp) unlinkWithWinRetry(temp, 3);
    return false;
  }
}

function inspectCacheEntryForEviction(file) {
  const info = safeLstat(file, 3);
  if (!info || !info.isFile()) return null;
  const expiredByMtime = Date.now() - info.mtimeMs >= DEFAULT_CACHE_TTL_MS;

  // Only remove our records. Retire pre-privacy-format entries on first use.
  const prefixText = runWithWinRetry(() => {
    const prefix = Buffer.alloc(72);
    const fd = fs.openSync(file, 'r');
    try {
      const bytesRead = fs.readSync(fd, prefix, 0, prefix.length, 0);
      return prefix.subarray(0, bytesRead).toString('utf8');
    } finally {
      fs.closeSync(fd);
    }
  }, 3);

  if (prefixText.startsWith('{"webAccessCache":2,')) {
    const deadline = prefixText.match(/"expiresAt":(\d+)/);
    const expiredByDeadline = Boolean(deadline && Date.now() >= Number(deadline[1]));
    const invalidated = prefixText.includes('"invalidated":true');
    return { shouldRemove: expiredByMtime || expiredByDeadline || invalidated };
  }
  if (prefixText.startsWith('{"url":')) {
    const old = JSON.parse(runWithWinRetry(() => fs.readFileSync(file, 'utf8'), 3));
    if (old.fetchedAt && Array.isArray(old.lines) && old.status) {
      return { shouldRemove: true };
    }
  }
  return { shouldRemove: false };
}

export function prepareCache(dir) {
  try {
    fs.mkdirSync(dir, { recursive: true, mode: 0o700 });
    const stat = fs.lstatSync(dir);
    if (!stat.isDirectory() || (process.getuid && stat.uid !== process.getuid())) return false;
    for (const name of fs.readdirSync(dir)) {
      if (/^[a-f0-9]{20}(?:\.v2)?\.json\.invalidated$/.test(name)) {
        const marker = path.join(dir, name);
        const target = marker.slice(0, -'.invalidated'.length);
        try {
          withKeyLock(target, () => {
            const parsed = readMarker(target);
            const {stat, error} = lstatChecked(target, 2);
            if (error || !parsed || parsed.unreadable) return;
            if (parsed.cleared || !stat || (parsed.identity && !sameIdentity(parsed.identity, statIdentity(stat)))) {
              unlinkWithWinRetry(marker, 3);
            }
          }, { blocking: false });
        } catch {
          /* concurrent eviction */
        }
        continue;
      }
      if (!/^[a-f0-9]{20}(?:\.v2)?\.json$/.test(name)) continue;
      const file = path.join(dir, name);
      try {
        const first = inspectCacheEntryForEviction(file);
        if (!first?.shouldRemove) continue;
        withKeyLock(
          file,
          () => {
            const verified = inspectCacheEntryForEviction(file);
            if (verified?.shouldRemove) {
              unlinkWithWinRetry(file, 3);
            }
          },
          { blocking: false },
        );
      } catch {
        /* concurrent eviction */
      }
    }
    return true;
  } catch {
    return false;
  }
}

// A single key has one current writer. Finishing an older request after a
// refresh (including a private response) must never republish its content.
export function beginRequest(file) {
  const token = crypto.randomUUID();
  let temp;
  try {
    return withKeyLock(file, () => {
      temp = writeTempWithWinRetry(file, token);
      fs.renameSync(temp, file + '.pending');
      temp = null;
      return token;
    }).value || null;
  } catch { return null; }
  finally { if (temp) unlinkWithWinRetry(temp); }
}

function isCurrentRequest(file, token) {
  if (token === undefined) return true;
  try {
    return Boolean(token && fs.lstatSync(file + '.pending').isFile() &&
      fs.readFileSync(file + '.pending', 'utf8') === token);
  } catch { return false; }
}

export function finishRequest(file, token) {
  if (token) withKeyLock(file, () => {
    if (isCurrentRequest(file, token)) unlinkWithWinRetry(file + '.pending');
  });
}

export function invalidateCache(file, token) {
  const locked = withKeyLock(file, () => {
    if (!isCurrentRequest(file, token)) return { ok: false, superseded: true };
    if (token === undefined) unlinkWithWinRetry(file + '.pending');
    const {stat, error} = lstatChecked(file);
    if (error) {
      recordInvalidationFence(file, null);
      return { ok: false, fenced: true, error };
    }
    if (!stat) {
      clearInvalidationFence(file);
      return { ok: true, unlinked: true, tombstoned: false, fenced: false, error: null };
    }
    if (!stat.isFile()) {
      const err = new Error('cache target is not a regular file');
      err.code = 'EISDIR';
      return { ok: false, unlinked: false, tombstoned: false, fenced: false, error: err };
    }
    const del = unlinkWithWinRetry(file);
    if (del.ok) {
      clearInvalidationFence(file);
      return { ok: true, unlinked: true, tombstoned: false, fenced: false, error: null };
    }
    const tombstoned = writeTombstoneUnlocked(file);
    const fenced = tombstoned ? false : recordInvalidationFence(file, stat);
    return { ok: false, unlinked: false, tombstoned, fenced, error: del.error };
  });
  if (locked.acquired) return locked.value;
  const stat = safeLstat(file, 2);
  if (stat?.isFile()) recordInvalidationFence(file, stat);
  else INVALIDATED_FILES.set(path.resolve(file), { webAccessCacheInvalidated: 1, cleared: false, identity: null, invalidatedAt: Date.now() });
  return {
    ok: false,
    unlinked: false,
    tombstoned: false,
    fenced: true,
    error: new Error('failed to acquire cache key lock for invalidation'),
  };
}

export function readCache(file, ttlMs, refresh = false) {
  if (refresh) {
    invalidateCache(file);
    return null;
  }
  try {
    const { stat, raw } = runWithWinRetry(() => {
      const stat = fs.lstatSync(file);
      if (!stat.isFile()) return { stat, raw: null };
      return { stat, raw: fs.readFileSync(file, 'utf8') };
    });
    if (raw === null) return null;
    if (isFenced(file, stat)) return null;
    const record = JSON.parse(raw);
    if (record.webAccessCache !== 2 || record.invalidated || !classifyUrlForJina(record.url).ok) return null;
    if (!Number.isFinite(record.expiresAt)) return null;
    if ('status' in record || 'lines' in record || 'fetchedAt' in record) {
      if (!Number.isInteger(record.status) || record.status < 200 || record.status >= 300 || record.status === 206 ||
          !Array.isArray(record.lines) || !record.lines.every(line => typeof line === 'string') ||
          !Array.isArray(record.warnings) || ![record.sections, record.tables].every(rows => Array.isArray(rows) &&
            rows.every(row => Number.isInteger(row?.start) && Number.isInteger(row.end) &&
              row.start >= 0 && row.end <= record.lines.length && row.start <= row.end))) return null;
    }
    if (Date.now() - stat.mtimeMs >= ttlMs || Date.now() >= record.expiresAt) {
      return null;
    }
    return record;
  } catch {
    return null;
  }
}

export function writeCache(file, payload, ttlMs, token) {
  if (token === null) return false;
  let temp = null;
  try {
    if (runWithWinRetry(() => fs.lstatSync(file, { throwIfNoEntry: false })?.isFile() === false)) {
      return false;
    }
    const data = {
      webAccessCache: 2,
      expiresAt: Date.now() + Math.min(ttlMs, DEFAULT_CACHE_TTL_MS),
      ...payload,
    };
    temp = writeTempWithWinRetry(file, JSON.stringify(data));
    const locked = withKeyLock(file, () => {
      if (!isCurrentRequest(file, token)) return false;
      runWithWinRetry(() => {
        if (fs.lstatSync(file, { throwIfNoEntry: false })?.isFile() === false) {
          const err = new Error('cache target is not a regular file');
          err.code = 'EISDIR';
          throw err;
        }
        fs.renameSync(temp, file);
      });
      temp = null;
      clearInvalidationFence(file);
      return true;
    });
    if (!locked.acquired || !locked.value) {
      if (temp) unlinkWithWinRetry(temp, 3);
      return false;
    }
    return Boolean(locked.value);
  } catch {
    if (temp) unlinkWithWinRetry(temp, 3);
    return false;
  }
}
