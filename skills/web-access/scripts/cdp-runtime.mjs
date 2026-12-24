import crypto from 'node:crypto';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

export function runtimeStatePath(port) {
  if (!Number.isInteger(Number(port)) || +port < 1 || +port > 65535) throw Error('Invalid port');
  return path.join(os.tmpdir(), 'web-access-runtime-' + (process.getuid?.() ?? 'local'), String(+port) + '.json');
}

export function createRuntimeToken() {
  return crypto.randomBytes(32).toString('base64url');
}

function verifyPrivate(file, directory = false) {
  const stat = fs.lstatSync(file, { throwIfNoEntry: false });
  if (!stat) return false;
  if (!(directory ? stat.isDirectory() : stat.isFile() && stat.nlink === 1) ||
      (process.getuid && (stat.uid !== process.getuid() || (stat.mode & 0o077)))) throw Error('Unsafe runtime path');
  return true;
}

export function writeRuntimeState(port, state) {
  const target = runtimeStatePath(port);
  const directory = path.dirname(target);
  fs.mkdirSync(directory, { recursive: true, mode: 0o700 });
  if (!verifyPrivate(directory, true)) throw Error('Missing runtime directory');
  verifyPrivate(target);
  const temp = target + '.' + crypto.randomUUID() + '.tmp';
  const fd = fs.openSync(temp, 'wx', 0o600);
  try {
    try { fs.writeFileSync(fd, JSON.stringify(state)); } finally { fs.closeSync(fd); }
    fs.renameSync(temp, target);
  } finally { fs.rmSync(temp, { force: true }); }
  if (!verifyPrivate(target)) throw Error('Missing runtime state');
  return target;
}

export function readRuntimeState(port) {
  try {
    const file = runtimeStatePath(port);
    if (!verifyPrivate(path.dirname(file), true) || !verifyPrivate(file)) return null;
    const state = JSON.parse(fs.readFileSync(file, 'utf8'));
    if (!state || state.port !== port || typeof state.token !== 'string' || !state.token) return null;
    return state;
  } catch {
    return null;
  }
}

export function removeRuntimeState(port, expectedPid = null) {
  const target = runtimeStatePath(port);
  try {
    if (!verifyPrivate(path.dirname(target), true) || !verifyPrivate(target)) return false;
    if (expectedPid !== null) {
      const current = JSON.parse(fs.readFileSync(target, 'utf8'));
      if (current?.pid !== expectedPid) return false;
    }
    fs.unlinkSync(target);
    return true;
  } catch {
    return false;
  }
}

export function bearerHeader(token) {
  return `Bearer ${token}`;
}

export function tokenMatches(header, token) {
  if (typeof header !== 'string' || !header.startsWith('Bearer ')) return false;
  const supplied = Buffer.from(header.slice(7));
  const expected = Buffer.from(token);
  return supplied.length === expected.length && crypto.timingSafeEqual(supplied, expected);
}

export function normalizeOwner(value) {
  return typeof value === 'string' ? value.trim().slice(0, 128) : '';
}

export function isOwnedTarget(managedTabs, targetId, owner) {
  if (!targetId || !owner) return false;
  return managedTabs.get(targetId)?.owner === owner;
}
