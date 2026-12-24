// Offline helper. Never connects to a browser or lists tabs.
import fs from 'node:fs';
import path from 'node:path';
import { randomUUID } from 'node:crypto';
import { knownBrowsers } from './browser-discovery.mjs';
import { isDirectRun, migrateLegacyData, readConfigPreference, userDataPaths } from './user-data.mjs';

const mcpKey = 'WEB_ACCESS_MCP_BROWSER';
const profileKey = 'WEB_ACCESS_BROWSER_PROFILE';
const legacyKey = 'WEB_ACCESS_CHROME_PROFILE';
// A paused writer is indistinguishable from an abandoned lock by age alone.
// Leave unverifiable locks for manual recovery instead of deleting another writer's lease.
function acquireLock(lockPath) {
  const owner = process.pid + '-' + randomUUID();
  const fd = fs.openSync(lockPath, 'wx', 0o600);
  try { fs.writeFileSync(fd, owner); } finally { fs.closeSync(fd); }
  return () => fs.lstatSync(lockPath, { throwIfNoEntry: false })?.isFile() && fs.readFileSync(lockPath, 'utf8') === owner;
}

function validName(name) {
  if (typeof name !== 'string' || !name.trim() || name !== name.trim() ||
      /[\x00-\x1f\x7f"\\]/u.test(name) || name.length > 128) throw Error('Invalid browser name');
  return name;
}

export function chooseMcp(names, pref) {
  if (!Array.isArray(names)) throw Error('Expected a JSON array of connected browser labels');
  names.forEach(validName);
  if (!names.length) return { action: 'stop', reason: 'disconnected' };
  if (pref === 'default') return { action: 'default' };
  if (pref?.startsWith('name:')) {
    const name = validName(pref.slice(5));
    return names.filter(n => n === name).length === 1
      ? { action: 'target', name } : { action: 'stop', reason: 'missing or ambiguous' };
  }
  if (pref && pref !== 'ask') throw Error('Invalid browser preference');
  if (!pref && names.length === 1) return { action: 'default' };
  return { action: 'ask', choices: names, unique: new Set(names).size === names.length };
}

export function profileChoices(browser, browsers = knownBrowsers()) {
  const source = browsers.find(b => b.id === browser);
  if (!source) throw Error('Unknown browser');
  const file = path.join(path.dirname(source.devToolsPath), 'Local State');
  const profiles = JSON.parse(fs.readFileSync(file, 'utf8')).profile?.info_cache ?? {};
  return Object.entries(profiles).filter(([dir]) => /^(Default|Profile [0-9]+)$/.test(dir))
    .map(([dir, info]) => ({ dir, name: String(info?.name || dir) }));
}

export function save(field, value, home) {
  const updates = new Map();
  if (field === 'mcp') {
    if (!['default', 'ask', 'clear'].includes(value)) {
      if (!value?.startsWith('name:')) throw Error('Expected name:LABEL, default, ask or clear');
      validName(value.slice(5));
    }
    updates.set(mcpKey, value === 'clear' ? '' : value);
  } else if (field === 'cdp') {
    if (value !== 'clear' && !/^(Default|Profile [0-9]+)$/.test(value)) throw Error('Invalid Profile directory');
    updates.set(profileKey, value === 'clear' ? '' : value);
    if (value === 'clear') updates.set(legacyKey, '');
  } else throw Error('Unknown preference');
  const { dir, config } = userDataPaths(home);
  fs.mkdirSync(dir, { recursive: true, mode: 0o700 });
  const lock = config + '.lock';
  const owned = acquireLock(lock);
  const tmp = config + '.' + randomUUID();
  try {
    if (!fs.existsSync(config)) migrateLegacyData({ home });
    const stat = fs.lstatSync(config, { throwIfNoEntry: false });
    if (stat && !stat.isFile()) throw Error('Unexpected configuration path');
    const old = stat ? fs.readFileSync(config, 'utf8') : '';
    const newline = old.includes('\r\n') ? '\r\n' : '\n';
    const bom = old.startsWith('\uFEFF') ? '\uFEFF' : '';
    let next = old.slice(bom.length);
    for (const [key, val] of updates) {
      const pattern = new RegExp('^[ \\t]*' + key + '[ \\t]*=[^\\r\\n]*', 'gm');
      const matches = next.match(pattern) || [];
      if (matches.length > 1) throw Error('Duplicate setting: ' + key);
      const line = key + '=' + val;
      if (matches.length) next = next.replace(pattern, () => line);
      else if (val) next += (next && !next.endsWith('\n') ? newline : '') + line + newline;
    }
    next = bom + next;
    if (next === old) return { changed: false };
    fs.writeFileSync(tmp, next, { flag: 'wx', mode: 0o600 });
    if (stat && fs.readFileSync(config, 'utf8') !== old) throw Error('Configuration changed, retry');
    if (!stat && fs.existsSync(config)) throw Error('Configuration created, retry');
    if (!owned()) throw Error('Configuration lock changed, retry');
    fs.renameSync(tmp, config);
    if (fs.readFileSync(config, 'utf8') !== next) throw Error('Configuration changed after publication');
    return { changed: true };
  } finally {
    try {
      fs.rmSync(tmp, { force: true });
      if (owned()) fs.unlinkSync(lock);
    } catch { console.warn('Preference cleanup failed; inspect configuration and lock before retrying'); }
  }
}

function main([cmd, arg, value, confirm]) {
  if (cmd === 'mcp') return chooseMcp(JSON.parse(arg), readConfigPreference(mcpKey));
  if (cmd === 'profiles') return profileChoices(arg);
  if (cmd === 'show') return { mcp: readConfigPreference(mcpKey),
    cdp: readConfigPreference(profileKey) || readConfigPreference(legacyKey) };
  if (cmd === 'set' && confirm === '--confirmed') return save(arg, value);
  throw Error('Use show | mcp JSON | profiles BROWSER | set mcp|cdp VALUE --confirmed');
}

if (isDirectRun(import.meta.url)) {
  try { console.log(JSON.stringify(main(process.argv.slice(2)))); }
  catch (e) { console.error(e.message); process.exitCode = 1; }
}
