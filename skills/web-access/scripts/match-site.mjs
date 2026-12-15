#!/usr/bin/env node
// 根据用户输入匹配站点经验文件（跨平台，替代 match-site.sh）
// 用法：node match-site.mjs "域名或别名" ["第二个域名" ...]
// 输出：匹配到的站点经验内容，无匹配则静默

import fs from 'node:fs';
import path from 'node:path';
import { sitePatternFiles } from './user-data.mjs';

const queries = [...new Set(process.argv.slice(2).map(s => s.trim()).filter(Boolean))];

if (!queries.length) {
  process.exit(0);
}

// Node resolves module symlinks. The invoked path keeps the client's merged references.
const mountedRoot = path.resolve(path.dirname(process.argv[1]), '..');
for (const [name, file] of sitePatternFiles(undefined, mountedRoot)) {
  const domain = name.replace(/\.md$/, '');
  const raw = fs.readFileSync(file, 'utf8');

  // 提取 aliases
  const aliasesLine = raw.split(/\r?\n/).find((l) => l.startsWith('aliases:')) || '';
  const aliases = aliasesLine
    .replace(/^aliases:\s*/, '')
    .replace(/^\[/, '').replace(/\]$/, '')
    .split(',')
    .map((v) => v.trim().replace(/^["']|["']$/g, ''))
    .filter(Boolean);

  // 构建匹配模式
  const escaped = (t) => t.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  const pattern = [`(?:^|[^a-z0-9.-])(?:[a-z0-9-]+\\.)*${escaped(domain)}(?=$|[^a-z0-9.-])`, ...aliases.map(escaped)].join('|');
  const matcher = new RegExp(pattern, 'i');
  if (!queries.some(query => matcher.test(query))) continue;

  // 跳过 frontmatter，输出正文
  const fences = [...raw.matchAll(/^---\s*$/gm)];
  const body = fences.length >= 2
    ? raw.slice(fences[1].index + fences[1][0].length).replace(/^\r?\n/, '')
    : raw;

  // 提取 updated / last_verified 日期与过期提醒（>90 天提示先验后用）
  const frontmatter = fences.length >= 2 ? raw.slice(fences[0].index + fences[0][0].length, fences[1].index) : '';
  const dateLine = frontmatter
    .split(/\r?\n/)
    .find((l) => /^(?:last_verified|updated)\s*:/i.test(l.trim())) || '';
  const verifiedDate = dateLine.replace(/^(?:last_verified|updated)\s*:\s*/i, '').trim().replace(/^["']|["']$/g, '');
  let metaTag = '';
  if (/^\d{4}-\d{2}-\d{2}$/.test(verifiedDate)) {
    const ageDays = Math.floor((Date.now() - Date.parse(`${verifiedDate}T00:00:00Z`)) / 86400000);
    metaTag = ageDays >= 90
      ? ` (updated: ${verifiedDate} | ⚠️ 已超 ${ageDays} 天，使用前优先验证页面现状)`
      : ` (updated: ${verifiedDate})`;
  }

  process.stdout.write(`--- 站点经验: ${domain}${metaTag} ---\n`);
  process.stdout.write(body.trimEnd() + '\n\n');
}
