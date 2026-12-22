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

  // 仅从 YAML frontmatter 提取 aliases 与日期，避免误匹配正文中的示例文本
  const frontMatch = raw.match(/^---\r?\n([\s\S]*?)\r?\n---(?:\r?\n|$)/);
  const frontmatter = frontMatch ? frontMatch[1] : '';
  const body = frontMatch ? raw.slice(frontMatch[0].length) : raw;

  const aliasesLine = frontmatter
    .split(/\r?\n/)
    .find((l) => /^aliases\s*:/i.test(l.trim())) || '';
  const aliases = aliasesLine
    .replace(/^\s*aliases\s*:\s*/i, '')
    .replace(/^\[/, '').replace(/\]$/, '')
    .split(',')
    .map((v) => v.trim().replace(/^["']|["']$/g, ''))
    .filter(Boolean);

  // 构建边界感知匹配模式：域名型别名走子域边界，英文词别名走词边界，避免 notv2ex.com / myxhslink.com 误命中
  const escaped = (t) => t.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  const aliasPattern = (alias) => {
    if (/^[a-z0-9-]+(?:\.[a-z0-9-]+)+$/i.test(alias)) {
      return `(?:^|[^a-z0-9.-])(?:[a-z0-9-]+\\.)*${escaped(alias)}(?=$|[^a-z0-9.-])`;
    }
    const lead = /^[a-z0-9]/i.test(alias) ? '(?:^|[^a-z0-9])' : '';
    const trail = /[a-z0-9]$/i.test(alias) ? '(?=$|[^a-z0-9])' : '';
    return `${lead}${escaped(alias)}${trail}`;
  };
  const pattern = [
    `(?:^|[^a-z0-9.-])(?:[a-z0-9-]+\\.)*${escaped(domain)}(?=$|[^a-z0-9.-])`,
    ...aliases.map(aliasPattern),
  ].join('|');
  const matcher = new RegExp(pattern, 'i');
  if (!queries.some(query => matcher.test(query))) continue;

  // 提取 updated / last_verified 日期与过期提醒（>90 天提示先验后用）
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
