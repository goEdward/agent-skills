#!/usr/bin/env node
// find-url - 从本地 Chromium 系浏览器（Chrome / Edge）书签/历史中检索 URL
// 用于定位公网搜索覆盖不到的目标（组织内部系统、SSO 后台、内网域名等）。
//
// 用法：
//   node find-url.mjs [关键词...] [--only bookmarks|history] [--limit N] [--since 1d|7h|YYYY-MM-DD]
//
//   <关键词>             空格分词、多词 AND，匹配 title + url；可省略
//   --only <source>      限定数据源（bookmarks / history），默认两者都查
//   --browser <id>       限定浏览器（chrome / chrome-canary / chromium / edge），默认遍历所有已安装的
//   --profile <dir>      限定一个配置目录名，须与 --browser 同用，找不到即停止
//   --limit N            条数上限，默认 20；0 = 不限
//   --since <window>     时间窗（仅作用于历史）。1d / 7h / 30m 或 YYYY-MM-DD
//   --sort recent|visits 历史排序：按最近访问 / 按访问次数，默认 recent
//   --raw                输出完整 URL（仅在用户明确要求访问该本地链接时使用；
//                        输出可能进入命令/工具日志，只能立即用于本地浏览器导航）
//
// 示例：
//   node find-url.mjs 财务小智
//   node find-url.mjs agent skills
//   node find-url.mjs github --since 7d --only history
//   node find-url.mjs --since 7d --only history --sort visits   # 最近一周高频网站
//   node find-url.mjs --since 2d --only history --limit 0
//   node find-url.mjs github --browser edge                     # 只查 Edge

import fs from 'node:fs';
import path from 'node:path';
import os from 'node:os';
import { execFileSync } from 'node:child_process';
import { knownBrowserDataDirs } from './browser-discovery.mjs';
import { copySqliteSnapshot } from './sqlite-snapshot.mjs';
import { redactUrl } from './url-safety.mjs';

// --- 参数解析 -----------------------------------------------------------
function parseArgs(argv) {
  const a = { keywords: [], only: null, browser: null, limit: 20, since: null, sort: 'recent', raw: false };
  const seen = new Set();
  for (let i = 0; i < argv.length; i++) {
    const v = argv[i];
    if (v.startsWith('--')) {
      if (seen.has(v)) die(v + ' 不能重复');
      seen.add(v);
      if (['--only','--browser','--profile','--limit','--since','--sort'].includes(v) &&
          (!argv[i+1]?.trim() || argv[i+1].startsWith('-'))) die(v + ' 需要值');
    }
    if (v === '--only')         a.only    = argv[++i];
    else if (v === '--browser' || v === '--profile') {
      const key = v.slice(2);
      const value = argv[++i];
      if (!value?.trim() || value.startsWith('--') || a[key]) die(`${v} 需唯一非空参数`);
      a[key] = value;
    }
    else if (v === '--limit')   a.limit = /^\d+$/.test(argv[++i]) ? Number(argv[i]) : NaN;
    else if (v === '--since')   a.since   = parseSince(argv[++i]);
    else if (v === '--sort')    a.sort    = argv[++i];
    else if (v === '--raw')     a.raw     = true;
    else if (v === '-h' || v === '--help') { printUsage(); process.exit(0); }
    else if (v.startsWith('--')) die(`未知参数: ${v}`);
    else a.keywords.push(v);
  }
  if (a.browser && !knownBrowserDataDirs().some(b => b.id === a.browser)) die('无效 --browser');
  if (a.profile && (!a.browser || ['.', '..'].includes(a.profile) ||
      /[\\/:]/.test(a.profile))) die('--profile 需配合 --browser 并使用配置目录名');
  if (a.only && !['bookmarks', 'history'].includes(a.only)) die(`--only 仅支持 bookmarks|history`);
  if (!['recent', 'visits'].includes(a.sort)) die(`--sort 仅支持 recent|visits`);
  if (!Number.isSafeInteger(a.limit) || a.limit < 0) die('--limit 需为非负整数');
  return a;
}

function parseSince(s) {
  if (!s) die('--since 需要值');
  const m = s.match(/^(\d+)([dhm])$/);
  if (m) {
    const n = parseInt(m[1], 10);
    const ms = { d: 86400000, h: 3600000, m: 60000 }[m[2]];
    const d = new Date(Date.now() - n * ms);
    if (!Number.isFinite(d.getTime())) die('无效 --since 时间范围');
    return d;
  }
  const dateOnly = s.match(/^(\d{4})-(\d{2})-(\d{2})$/);
  if (dateOnly) {
    const y = Number(dateOnly[1]);
    const mo = Number(dateOnly[2]);
    const day = Number(dateOnly[3]);
    const local = new Date(y, mo - 1, day);
    if (local.getFullYear() === y && local.getMonth() === mo - 1 && local.getDate() === day) {
      return local;
    }
    die(`无效 --since 值: ${s}（用 1d / 7h / 30m / YYYY-MM-DD）`);
  }
  die('无效 --since 值（用 1d / 7h / 30m / YYYY-MM-DD）');
}

function die(msg) { console.error(msg); process.exit(1); }
function printUsage() {
  const lines = fs.readFileSync(new URL(import.meta.url), 'utf8').split(/\r?\n/).slice(1);
  const doc = [];
  for (const line of lines) {
    if (!line.startsWith('//')) break;
    doc.push(line.replace(/^\/\/ ?/, ''));
  }
  console.error(doc.join('\n'));
}

// --- Profile 枚举 -------------------------------------------------------
function listProfiles(dataDir) {
  try {
    const state = JSON.parse(fs.readFileSync(path.join(dataDir, 'Local State'), 'utf-8'));
    const info = state?.profile?.info_cache || {};
    const list = Object.keys(info).map(dir => ({ dir, name: info[dir].name || dir }));
    if (list.length) return list;
  } catch { /* 回退 */ }
  return [{ dir: 'Default', name: 'Default' }];
}

// --- 书签检索 -----------------------------------------------------------
function searchBookmarks(profileDir, profileName, browserLabel, keywords) {
  const file = path.join(profileDir, 'Bookmarks');
  const data = JSON.parse(fs.readFileSync(file, 'utf-8'));
  if (!data?.roots || typeof data.roots !== 'object' || Array.isArray(data.roots) ||
      !Object.keys(data.roots).length) throw Error('Invalid bookmarks');
  if (!keywords.length) return [];  // 书签无时间维度，无关键词不返回

  const needles = keywords.map(k => k.toLowerCase());
  const out = [];
  function walk(node, trail) {
    if (node?.type === 'url' ? typeof node.url !== 'string' : !Array.isArray(node?.children))
      throw Error('Invalid bookmark node');
    if (node.type === 'url') {
      const hay = `${node.name || ''} ${node.url || ''}`.toLowerCase();
      if (needles.every(n => hay.includes(n))) {
        out.push({ browser: browserLabel, profile: profileName, name: node.name || '', url: node.url || '', folder: trail.join(' / ') });
      }
    }
    if (Array.isArray(node.children)) {
      const sub = node.name ? [...trail, node.name] : trail;
      for (const c of node.children) walk(c, sub);
    }
  }
  for (const root of Object.values(data.roots || {})) walk(root, []);
  return out;
}

// --- 历史检索（SQLite 运行时锁定，复制到权限收紧的临时快照） ------------
const WEBKIT_EPOCH_DIFF_US = 11644473600000000n;  // 1601→1970 微秒差

let builtinSqlitePromise = null;
function loadBuiltinSqlite() {
  if (!builtinSqlitePromise) {
    builtinSqlitePromise = import('node:sqlite').catch(() => null);
  }
  return builtinSqlitePromise;
}

async function querySqliteRows(dbPath, sql) {
  const sqlite = await loadBuiltinSqlite();
  if (sqlite?.DatabaseSync) {
    const db = new sqlite.DatabaseSync(dbPath, { readOnly: true });
    try {
      return db.prepare(sql).all().map(row => ({
        title: row.title ?? '',
        url: row.url ?? '',
        visit: row.visit ?? '',
        visit_count: Number(row.visit_count ?? 0),
      }));
    } finally {
      db.close();
    }
  }
  const raw = execFileSync('sqlite3', ['-separator', '\t', dbPath, sql], { encoding: 'utf-8', maxBuffer: 50 * 1024 * 1024 });
  return raw.replace(/\r?\n$/, '').split(/\r?\n/).filter(Boolean).map(line => {
    const [title, url, visit, visit_count] = line.split('\t');
    return { title, url, visit, visit_count: parseInt(visit_count, 10) };
  });
}

async function searchHistory(profileDir, profileName, browserLabel, keywords, since, limit, sort) {
  const src = path.join(profileDir, 'History');
  fs.accessSync(src, fs.constants.R_OK);
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'browser-history-'));
  const tmp = path.join(dir, 'History');
  try {
    // Chromium 正在运行时，最新记录可能仍在 WAL 中；复制完整快照避免漏掉近期历史。
    copySqliteSnapshot(src, tmp);
    const conds = ['last_visit_time > 0'];
    for (const kw of keywords) {
      const esc = kw.toLowerCase()
        .replace(/\\/g, '\\\\')
        .replace(/%/g, '\\%')
        .replace(/_/g, '\\_')
        .replace(/'/g, "''");
      conds.push(`LOWER(COALESCE(title, '') || ' ' || COALESCE(url, '')) LIKE '%${esc}%' ESCAPE '\\'`);
    }
    if (since) {
      const webkitUs = BigInt(since.getTime()) * 1000n + WEBKIT_EPOCH_DIFF_US;
      conds.push(`last_visit_time >= ${webkitUs}`);
    }
    const limitClause = limit === 0 ? -1 : limit;
    const orderBy = sort === 'visits'
      ? 'visit_count DESC, last_visit_time DESC'
      : 'last_visit_time DESC';
    const sql = `SELECT
      REPLACE(REPLACE(REPLACE(COALESCE(title, ''), char(13), ' '), char(10), ' '), char(9), ' ') AS title,
      REPLACE(REPLACE(REPLACE(COALESCE(url, ''), char(13), ''), char(10), ''), char(9), '') AS url,
      datetime((last_visit_time - 11644473600000000)/1000000, 'unixepoch', 'localtime') AS visit,
      visit_count
      FROM urls WHERE ${conds.join(' AND ')}
      ORDER BY ${orderBy} LIMIT ${limitClause};`;

    const rows = await querySqliteRows(tmp, sql);
    return rows.map(row => ({ browser: browserLabel, profile: profileName, ...row }));
  } finally {
    for (const suffix of ['', '-wal', '-shm', '-journal']) {
      try { fs.unlinkSync(tmp + suffix); } catch { /* retry in recursive cleanup */ }
    }
    fs.rmSync(dir, {recursive: true, force: true, maxRetries: 3});
  }
}

// --- 输出格式化 ---------------------------------------------------------
// 用 `|` 作字段分隔符；字段内含 `|` 的替换成 `│`（全宽竖线）避免歧义
const clean = s => String(s ?? '').replaceAll('|', '│').trim();
const displayUrl = url => args.raw ? url : redactUrl(url);

function originTag(item, showBrowser, showProfile) {
  if (showProfile) return '@' + clean(item.browser) + '/' + clean(item.profileDir) + ' (' + clean(item.profile) + ')';
  if (showBrowser) return '@' + clean(item.browser);
  return null;
}

function printBookmarks(items, showBrowser, showProfile) {
  console.log(`[书签] ${items.length} 条`);
  for (const b of items) {
    const segs = [clean(b.name) || '(无标题)', clean(displayUrl(b.url))];
    if (b.folder) segs.push(clean(b.folder));
    const tag = originTag(b, showBrowser, showProfile);
    if (tag) segs.push(tag);
    console.log('  ' + segs.join(' | '));
  }
}

function printHistory(items, showBrowser, showProfile, sortLabel) {
  console.log(`[历史] ${items.length} 条（${sortLabel}）`);
  for (const h of items) {
    const segs = [clean(h.title) || '(无标题)', clean(displayUrl(h.url)), h.visit];
    if (h.visit_count > 1) segs.push(`visits=${h.visit_count}`);
    const tag = originTag(h, showBrowser, showProfile);
    if (tag) segs.push(tag);
    console.log('  ' + segs.join(' | '));
  }
}

// --- main ---------------------------------------------------------------
const args = parseArgs(process.argv.slice(2));

let browsers = knownBrowserDataDirs().filter(b => fs.existsSync(b.dir));
if (args.browser) {
  const filtered = browsers.filter(b => b.id === args.browser);
  if (!filtered.length) {
    const available = browsers.map(b => b.id).join('、') || '无';
    die(`未找到浏览器 ${args.browser} 的用户数据目录（已检测到：${available}）`);
  }
  browsers = filtered;
}
if (!browsers.length) die('未找到任何浏览器（Chrome / Edge）的用户数据目录');

const doBookmarks = args.only !== 'history';
const doHistory   = args.only !== 'bookmarks';

const bookmarks = [];
const history = [];
for (const browser of browsers) {
  let profiles = listProfiles(browser.dir);
  if (args.profile) {
    profiles = profiles.filter(p => p.dir === args.profile);
    if (profiles.length !== 1 || !fs.existsSync(path.join(browser.dir, args.profile))) {
      die('未找到指定的 Profile，已停止');
    }
  }
  for (const p of profiles) {
    const pDir = path.join(browser.dir, p.dir);
    for (const source of ['bookmarks', 'history']) {
      if (source === 'bookmarks' ? !doBookmarks : !doHistory) continue;
      try {
        const rows = source === 'bookmarks'
          ? searchBookmarks(pDir, p.name, browser.id, args.keywords)
          : await searchHistory(pDir, p.name, browser.id, args.keywords, args.since, args.limit, args.sort);
        const dest = source === 'bookmarks' ? bookmarks : history;
        for (const row of rows) dest.push({ ...row, profileDir: p.dir });
      } catch (err) {
        const reason = err.code === 'ENOENT' ? (err.syscall?.startsWith('spawn') ? '缺少 sqlite3' : '源文件不存在')
          : err.code || '格式错误';
        console.error(`[find-url] 部分覆盖 ${browser.id}/${p.dir} ${source} 读取失败：${reason}`);
        process.exitCode = 1;
      }
    }
  }
}

// 历史跨 profile/浏览器 合并后按指定 sort 重排 + 切顶
if (args.sort === 'visits') {
  history.sort((a, b) => (b.visit_count || 0) - (a.visit_count || 0) || (b.visit || '').localeCompare(a.visit || ''));
} else {
  history.sort((a, b) => (b.visit || '').localeCompare(a.visit || ''));
}
const bookmarksOut = args.limit === 0 ? bookmarks : bookmarks.slice(0, args.limit);
const historyOut   = args.limit === 0 ? history   : history.slice(0, args.limit);

// 仅当结果真的横跨多个 browser/profile 时才输出 @ 标注（避免单源场景噪音）
const seenBrowsers = new Set([...bookmarksOut, ...historyOut].map(x => x.browser));
const seenProfiles = new Set([...bookmarksOut, ...historyOut].map(x => JSON.stringify([x.browser, x.profileDir])));
const showBrowser = seenBrowsers.size > 1;
const showProfile = seenProfiles.size > 1;

const sortLabel = args.sort === 'visits' ? '按访问次数' : '按最近访问';
if (doBookmarks) printBookmarks(bookmarksOut, showBrowser, showProfile);
if (doBookmarks && doHistory) console.log();
if (doHistory)   printHistory(historyOut, showBrowser, showProfile, sortLabel);

if (!args.keywords.length && doBookmarks && !doHistory) {
  console.error('\n提示：书签无时间维度，无关键词查询无意义。加关键词或切换 --only history。');
}
