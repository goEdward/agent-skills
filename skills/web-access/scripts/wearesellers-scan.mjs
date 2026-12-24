#!/usr/bin/env node
// 知无不言（wearesellers.com）三层漏斗大样本调研辅助脚本（跨平台、零依赖，需 Node.js 22+）
// 用法：
//   node wearesellers-scan.mjs search --queries "精铺,小批量,测款" --pages 5 --out index.json
//   node wearesellers-scan.mjs enrich --in index.json --years 2025,2026 --max 200 --out scored.json

import { runSurvey } from './seller-survey.mjs';
import { isDirectRun } from './user-data.mjs';
import fs from 'node:fs';
import path from 'node:path';

const BASE_URL = 'https://www.wearesellers.com';
const DEFAULT_UA =
  'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/136.0.0.0 Safari/537.36';

const POSITIVE_SIGNALS = [
  '复盘', '实操', '实盘', '经验', '总结', '踩坑', '避坑', '利润表', '回款',
  '成本', 'SOP', '拆解', '测款', '盈利', '亏损', '架构', '数据', '真实',
  '对比', '预算', '毛利', '净利', '周转', '转化率', '退货率', '投产比',
  '单干', '团队', '提成', '考核', '双休', '大小周', '加班'
];

const NEGATIVE_SIGNALS = [
  '小白求助', '新手求带', '求大佬带', '免费领', '加微', '加v', 'vx:', '微信:',
  '代运营合作', '测评资源', '清货渠道', '承接', '专业申诉', '检测认证'
];

const BUSINESS_METRIC_RE =
  /\d+(?:\.\d+)?\s*(?:%|w|W|万|k|K|千|单|美金|美元|\$|元|天|周|月|年|pcs|PCS|件|箱|小时|h|人|条|款|倍|kg|KG|年经验)/g;

const METRIC_TERM_RE = /\b(?:ACoS|ACOS|TACoS|ROI|CTR|CVR|ROAS|FBA|FBM|IPI|BSR|MOQ|SKU|ASIN|KPI|OKR)\b/gi;

export function decodeHtmlEntities(text) {
  if (!text) return '';
  return text
    .replace(/&nbsp;/gi, ' ')
    .replace(/&amp;/gi, '&')
    .replace(/&lt;/gi, '<')
    .replace(/&gt;/gi, '>')
    .replace(/&quot;/gi, '"')
    .replace(/&#39;|&apos;/gi, "'")
    .replace(/&#(\d+);/g, (_, n) => {
      const code = Number(n);
      return Number.isInteger(code) && code >= 0 && code <= 0x10ffff ? String.fromCodePoint(code) : '';
    })
    .replace(/&#x([0-9a-f]+);/gi, (_, hex) => {
      const code = parseInt(hex, 16);
      return Number.isInteger(code) && code >= 0 && code <= 0x10ffff ? String.fromCodePoint(code) : '';
    });
}

export function stripHtml(html) {
  if (!html) return '';
  const cleaned = html
    .replace(/<script[\s\S]*?<\/script>/gi, ' ')
    .replace(/<style[\s\S]*?<\/style>/gi, ' ')
    .replace(/<br\s*\/?>/gi, '\n')
    .replace(/<\/(?:p|div|li|tr|h[1-6]|blockquote)>/gi, '\n')
    .replace(/<[^>]+>/g, ' ');
  return decodeHtmlEntities(cleaned)
    .replace(/\r\n?/g, '\n')
    .replace(/[ \t\f\v]+/g, ' ')
    .replace(/\n[ \t]+/g, '\n')
    .replace(/\n{3,}/g, '\n\n')
    .trim();
}

function extractBalancedDivByMarker(html, markerRegex) {
  const match = markerRegex.exec(html);
  if (!match) return '';
  const openStart = match.index;
  const openEnd = html.indexOf('>', openStart);
  if (openEnd === -1) return '';

  const tagRe = /<\/?div\b[^>]*>/gi;
  tagRe.lastIndex = openEnd + 1;
  let depth = 1;
  let endIndex = -1;
  let token;
  while ((token = tagRe.exec(html)) !== null) {
    if (token[0].startsWith('</')) {
      depth -= 1;
      if (depth === 0) {
        endIndex = token.index;
        break;
      }
    } else if (!token[0].endsWith('/>')) {
      depth += 1;
    }
  }
  if (endIndex === -1) return '';
  return html.slice(openEnd + 1, endIndex);
}

export function parseSearchResultHtml(html, keyword = '') {
  if (!html || !html.includes('/question/')) return [];
  const blocks = html.split(/<div\b[^>]*class=["'][^"']*\baw-item\b/i);
  const results = [];
  for (const block of blocks.slice(1)) {
    const linkMatch = block.match(
      /<a\b[^>]*\bhref=["']((?:https?:\/\/(?:www\.)?wearesellers\.com)?\/question\/(\d+))(?:[?#/][^"']*)?["'][^>]*>([\s\S]*?)<\/a>/i
    );
    if (!linkMatch) continue;
    const id = linkMatch[2];
    const url = 'https://www.wearesellers.com/question/' + id;
    const title = stripHtml(linkMatch[3]).replace(/\s+/g, ' ').trim();
    const metaMatch = block.match(
      /(\d+)\s*个回复\s*[•·]\s*(\d+)\s*人关注\s*[•·]\s*(\d+)\s*次浏览\s*[•·]\s*发布于\s*(\d{4}-\d{2}-\d{2})/
    );
    const replies = metaMatch ? Number(metaMatch[1]) : 0;
    const followers = metaMatch ? Number(metaMatch[2]) : 0;
    const views = metaMatch ? Number(metaMatch[3]) : 0;
    const date = metaMatch ? metaMatch[4] : 'unknown';

    results.push({
      id,
      url,
      title,
      replies,
      followers,
      views,
      date,
      keywords: keyword ? [keyword] : []
    });
  }
  return results;
}

export function parseQuestionStaticHtml(html) {
  if (!html) {
    return { ok: false, reason: 'empty_html', opBody: '', bodyLength: 0, repliesOnPage: null, hasStaticAnswers: false };
  }

  const lower = html.toLowerCase();
  const isLoginWall =
    (lower.includes('account/login') || lower.includes('请先登录')) &&
    !html.includes('aw-question-detail') &&
    !html.includes('markitup-box');
  if (isLoginWall) {
    return { ok: false, reason: 'login_wall', opBody: '', bodyLength: 0, repliesOnPage: null, hasStaticAnswers: false };
  }

  let rawBody = extractBalancedDivByMarker(html, /<div\b[^>]*class=["'][^"']*\bcontent\b[^"']*\bmarkitup-box\b[^"']*["'][^>]*>/i);
  if (!rawBody) {
    rawBody = extractBalancedDivByMarker(html, /<div\b[^>]*class=["'][^"']*\bmarkitup-box\b[^"']*\bcontent\b[^"']*["'][^>]*>/i);
  }
  if (!rawBody) {
    const detailSection = extractBalancedDivByMarker(html, /<div\b[^>]*class=["'][^"']*\baw-question-detail\b[^"']*["'][^>]*>/i);
    if (detailSection) {
      rawBody = extractBalancedDivByMarker(detailSection, /<div\b[^>]*class=["'][^"']*\bmarkitup-box\b[^"']*["'][^>]*>/i);
    }
  }

  const opBody = stripHtml(rawBody);
  const replyMatch = html.match(/(\d+)\s*个回复/);
  const repliesOnPage = replyMatch ? Number(replyMatch[1]) : null;
  const hasStaticAnswers = /id=["']answer_list_\d+["']/.test(html);

  const h1Match = html.match(/<h1[^>]*>([\s\S]*?)<\/h1>/i);
  const titleOnPage = h1Match ? stripHtml(h1Match[1]).replace(/\s+/g, ' ').trim() : '';

  return {
    ok: opBody.length > 0 || Boolean(titleOnPage),
    reason: opBody.length > 0 ? 'ok' : titleOnPage ? 'empty_body' : 'parse_failed',
    titleOnPage,
    opBody,
    bodyLength: opBody.length,
    repliesOnPage,
    hasStaticAnswers
  };
}

export function scorePostQuality(item, options = {}) {
  const nowMs = options.nowMs ?? Date.now();
  const lowReplyThreshold = options.lowReplyThreshold ?? 15;

  const title = item.title || '';
  const body = item.opBody || '';
  const combined = `${title}\n${body}`;
  const bodyLength = body.length;
  const views = Math.max(0, Number(item.views) || 0);
  const followers = Math.max(0, Number(item.followers) || 0);
  const replies = Math.max(0, Number(item.replies) || 0);

  // 1. Follow / bookmark conversion rate (0..28 pts)
  const followRate = views > 0 ? followers / views : 0;
  const followToReply = followers / Math.max(1, replies);
  const followRateScore = Math.min(20, (followRate / 0.015) * 20);
  const silentBookmarkBonus = followers >= 5 && followToReply >= 2.5 ? Math.min(8, followToReply * 1.4) : 0;
  const bookmarkScore = Math.min(28, followRateScore + silentBookmarkBonus);

  // 2. OP body length & structure depth (0..26 pts)
  let lengthScore = 0;
  if (bodyLength >= 1200) lengthScore = 26;
  else if (bodyLength >= 600) lengthScore = 20 + ((bodyLength - 600) / 600) * 6;
  else if (bodyLength >= 250) lengthScore = 11 + ((bodyLength - 250) / 350) * 9;
  else if (bodyLength >= 100) lengthScore = 4 + ((bodyLength - 100) / 150) * 7;
  else if (bodyLength > 0) lengthScore = 2;

  // 3. Concrete business numeric & metric density (0..22 pts)
  const metricMatches = combined.match(BUSINESS_METRIC_RE) || [];
  const termMatches = combined.match(METRIC_TERM_RE) || [];
  const numericSignalCount = metricMatches.length + termMatches.length;
  const numericScore = Math.min(22, numericSignalCount * 2.5);

  // 4. Keyword quality adjustment (-12..14 pts)
  let posHits = 0;
  for (const w of POSITIVE_SIGNALS) {
    if (combined.includes(w)) posHits += 1;
  }
  let negHits = 0;
  const lowerCombined = combined.toLowerCase();
  for (const w of NEGATIVE_SIGNALS) {
    if (lowerCombined.includes(w.toLowerCase())) negHits += 1;
  }
  const keywordAdjustment = Math.max(-12, Math.min(14, posHits * 2.2 - negHits * 6));

  // 5. Time-normalized freshness boost (0..10 pts)
  let ageDays = null;
  let freshnessScore = 0;
  if (/^\d{4}-\d{2}-\d{2}$/.test(item.date || '')) {
    const postMs = Date.parse(`${item.date}T00:00:00Z`);
    if (Number.isFinite(postMs)) {
      ageDays = Math.max(1, Math.floor((nowMs - postMs) / 86400000));
      const dailyViews = views / ageDays;
      const dailyFollows = followers / ageDays;
      if (ageDays <= 180) {
        freshnessScore = Math.min(10, Math.min(5, dailyViews / 20) + Math.min(5, dailyFollows * 4));
      } else if (ageDays <= 365) {
        freshnessScore = Math.min(5, dailyFollows * 2.5);
      }
    }
  }

  const rawScore = bookmarkScore + lengthScore + numericScore + Math.max(0, keywordAdjustment) + freshnessScore + Math.min(0, keywordAdjustment);
  const qualityScore = Math.round(Math.max(0, Math.min(100, rawScore)) * 10) / 10;

  const isHiddenGem =
    replies <= lowReplyThreshold &&
    negHits === 0 &&
    ((bodyLength >= 250 && qualityScore >= 42) ||
      (followers >= 30 && followToReply >= 2.5 && qualityScore >= 32));

  return {
    qualityScore,
    isHiddenGem,
    signals: {
      followRate: Math.round(followRate * 10000) / 10000,
      followToReply: Math.round(followToReply * 100) / 100,
      bodyLength,
      numericSignalCount,
      keywordAdjustment: Math.round(keywordAdjustment * 10) / 10,
      ageDays
    }
  };
}

export function selectL2Targets(items, options = {}) {
  const maxFetch = Math.max(1, options.maxFetch ?? 150);
  const lowReplyThreshold = options.lowReplyThreshold ?? 15;
  const lowReplyShare = Math.min(0.8, Math.max(0.2, options.lowReplyShare ?? 0.5));

  if (items.length <= maxFetch) return [...items];

  const highReplyPool = items
    .filter((it) => (it.replies || 0) > lowReplyThreshold)
    .sort((a, b) => {
      const scoreA = (a.followers || 0) * 1.5 + (a.replies || 0);
      const scoreB = (b.followers || 0) * 1.5 + (b.replies || 0);
      return scoreB - scoreA || String(b.date || '').localeCompare(String(a.date || ''));
    });

  // 低回复池按“关注率 + 关注数 + 新鲜度”预筛，专捞被回复数埋没的干货主帖
  const lowReplyPool = items
    .filter((it) => (it.replies || 0) <= lowReplyThreshold)
    .sort((a, b) => {
      const frA = (a.views || 0) > 0 ? (a.followers || 0) / a.views : 0;
      const frB = (b.views || 0) > 0 ? (b.followers || 0) / b.views : 0;
      const preA = frA * 4000 + (a.followers || 0) * 1.8;
      const preB = frB * 4000 + (b.followers || 0) * 1.8;
      return preB - preA || String(b.date || '').localeCompare(String(a.date || ''));
    });

  const targetLow = Math.round(maxFetch * lowReplyShare);
  const targetHigh = maxFetch - targetLow;
  const picked = [];
  const seen = new Set();

  for (const it of [...highReplyPool.slice(0, targetHigh), ...lowReplyPool.slice(0, targetLow)]) {
    if (seen.has(it.id)) continue;
    picked.push(it);
    seen.add(it.id);
  }
  for (const it of [...lowReplyPool, ...highReplyPool]) {
    if (picked.length >= maxFetch) break;
    if (seen.has(it.id)) continue;
    picked.push(it);
    seen.add(it.id);
  }
  return picked;
}

export function buildBalancedSelection(items, options = {}) {
  const total = Math.max(1, options.total ?? 15);
  const hiddenGemRatio = Math.min(0.8, Math.max(0.1, options.hiddenGemRatio ?? 0.4));
  const lowReplyThreshold = options.lowReplyThreshold ?? 15;

  const targetHidden = Math.max(1, Math.round(total * hiddenGemRatio));
  const targetHot = Math.max(1, total - targetHidden);

  const hotPool = [...items]
    .filter((it) => (it.replies || 0) > lowReplyThreshold)
    .sort((a, b) => {
      const scoreA = (a.qualityScore || 0) * 0.55 + Math.min(100, Math.log10((a.replies || 0) + 1) * 45) * 0.45;
      const scoreB = (b.qualityScore || 0) * 0.55 + Math.min(100, Math.log10((b.replies || 0) + 1) * 45) * 0.45;
      return scoreB - scoreA || (b.replies || 0) - (a.replies || 0);
    });

  const hiddenPool = [...items]
    .filter((it) => (it.replies || 0) <= lowReplyThreshold && ((it.bodyLength || 0) >= 150 || (it.followers || 0) >= 30))
    .sort((a, b) => {
      const gemA = a.isHiddenGem ? 1 : 0;
      const gemB = b.isHiddenGem ? 1 : 0;
      if (gemA !== gemB) return gemB - gemA;
      return (b.qualityScore || 0) - (a.qualityScore || 0) || (b.followers || 0) - (a.followers || 0);
    });

  const picked = [];
  const seen = new Set();

  for (const it of hotPool.slice(0, targetHot)) {
    picked.push({ ...it, bucket: 'hot' });
    seen.add(it.id);
  }
  for (const it of hiddenPool) {
    if (picked.filter((x) => x.bucket === 'hidden_gem').length >= targetHidden) break;
    if (seen.has(it.id)) continue;
    picked.push({ ...it, bucket: 'hidden_gem' });
    seen.add(it.id);
  }
  // Backfill if one bucket had fewer items than requested
  for (const it of [...hotPool, ...hiddenPool]) {
    if (picked.length >= total) break;
    if (seen.has(it.id)) continue;
    picked.push({ ...it, bucket: (it.replies || 0) <= lowReplyThreshold ? 'hidden_gem' : 'hot' });
    seen.add(it.id);
  }

  return {
    hotTop: hotPool.slice(0, Math.max(targetHot, 10)),
    hiddenGemTop: hiddenPool.slice(0, Math.max(targetHidden, 10)),
    recommendedL3: picked
  };
}

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function jitter(baseMs) {
  const spread = baseMs * 0.3;
  return Math.max(0, Math.round(baseMs - spread + Math.random() * spread * 2));
}

export function parseCliArgs(argv) {
  const [command, ...rest] = argv;
  const opts = {};
  for (let i = 0; i < rest.length; i += 1) {
    const arg = rest[i];
    if (!arg.startsWith('--')) continue;
    const eq = arg.indexOf('=');
    if (eq > 2) {
      opts[arg.slice(2, eq)] = arg.slice(eq + 1);
      continue;
    }
    const key = arg.slice(2);
    const next = rest[i + 1];
    if (!next || next.startsWith('--')) {
      opts[key] = true;
    } else {
      opts[key] = next;
      i += 1;
    }
  }
  return { command, opts };
}

function printHelp() {
  const text = `知无不言（wearesellers.com）三层漏斗扫描工具

用法：
  node wearesellers-scan.mjs search --queries "词1,词2,词3" [选项]
  node wearesellers-scan.mjs enrich --in index.json [选项]

  node wearesellers-scan.mjs probe --queries "词1,词2,词3" [--exact] [--limit 6] [--delay 350] [--json]
  node wearesellers-scan.mjs survey | survey-js | comments-js --queries "词一,词二" [--terms "同义词"] [--must "维度A1|维度A2,维度B1|维度B2"] [--exact-any] [--mode quick|normal|deep|large]
  node wearesellers-scan.mjs expand-js [--cdp]
  probe 仅拉第 1 页标题与状态（区分空结果/限流/登录墙），适合多词快速摸底；--exact 要求标题命中完整词组。
  survey 直接读取公开索引和主帖。*-js 只生成单行 Browser MCP 命令，--cdp 输出表达式。
  expand-js 点击当前页所有未展开的非零楼中楼按钮；comments-js --slim [--max-chars 420] [--offset 0] [--limit 15] 返回精简回答与楼中楼（含 opDate、回复时间、服务商 v 与 ≥30 天后续 f 标记）。
  --must 逗号分隔必含维度、| 分隔同义词（复合查询防跑偏）；--exact-any 要求标题命中至少一个完整查询词组；--start-page N 从第 N 页继续，--skip 已读帖子ID列表，--exclude 标题排除词，均以逗号分隔。

search 选项（L1 索引发现层）：
  --queries <列表>     必填，逗号分隔的中文关键词
  --pages <数>         每个关键词最多翻页数（默认 5）
  --years <列表>       仅保留指定年份（如 2025,2026），不填则全部保留
  --max-items <数>     最多收录去重帖子数（默认 800）
  --delay <毫秒>       翻页间隔基准毫秒数（默认 150）
  --out <路径>         输出 JSON 文件路径（必填或输出到 stdout）

enrich 选项（L2 主帖静态淘金层）：
  --in <路径>          必填，search 生成的索引 JSON 路径
  --years <列表>       仅对指定年份的帖子抓取静态正文（如 2025,2026）
  --max <数>           最多抓取静态主帖数量（默认 150）
  --concurrency <数>   并发数（默认 5，建议 ≤ 6）
  --delay <毫秒>       每批间隔基准毫秒数（默认 200）
  --low-reply-max <数> 低回复遗珠阈值（默认 15，回复 ≤ 该值进入遗珠池）
  --top <数>           推荐进入 L3 登录态精读的帖子总数（默认 15，约 60% 热议 + 40% 遗珠）
  --out <路径>         输出打分结果 JSON 路径
`;
  process.stdout.write(text);
}

// This site's policy uses a flat front matter map. Ambiguous YAML must not
// silently grant permission to bypass the browser.
export function checkSellerPolicy(text) {
  const header = /^---[ \t]*\r?\n([\s\S]*?)^---[ \t]*(?:\r?\n|$)/m;
  const match = header.exec(text.replace(/^\uFEFF/, ''));
  const fail = () => { throw Error('Browser only: restricted or invalid site policy, use survey-js or comments-js'); };
  if (!match || match.index !== 0) fail();
  const fields = new Map();
  for (const raw of match[1].split(/\r?\n/)) {
    const line = raw.replace(/(?:^|\s+)#.*$/, '').trim();
    if (!line) continue;
    const pair = /^([\w-]+)\s*:\s*(.+)$/.exec(line);
    if (!pair || fields.has(pair[1]) || !['domain','browser_only','bundled','aliases','updated'].includes(pair[1])) fail();
    fields.set(pair[1], pair[2]);
  }
  if (fields.get('domain')?.toLowerCase() !== 'wearesellers.com' ||
      (fields.has('browser_only') && !/^false$/i.test(fields.get('browser_only')))) fail();
}

export async function probeQueries(opts, fetchImpl = fetch) {
  const queries = [...new Set(String(opts.queries || '').split(/[,，]/).map((s) => s.trim()).filter(Boolean))];
  if (!queries.length || queries.length > 12 || opts.queries === true) {
    throw new Error('probe 需要 --queries 参数（1–12 个逗号分隔关键词）');
  }
  const exact = Boolean(opts.exact);
  const limit = Math.max(1, Math.min(20, Number(opts.limit) || 6));
  const delayMs = Math.max(250, Number(opts.delay) || 350);
  const results = [];
  let consecutiveErrors = 0;
  let stoppedReason = null;

  for (let i = 0; i < queries.length; i += 1) {
    const q = queries[i];
    if (stoppedReason) {
      results.push({ query: q, status: 'skipped', httpStatus: null, rawHits: 0, matchedHits: 0, items: [] });
      continue;
    }
    if (i > 0) await sleep(jitter(delayMs));
    const url = `${BASE_URL}/esearch/ajax/search_result_v2/?q=${encodeURIComponent(q)}&search_type=questions&time_filter=all&page=1`;
    try {
      const res = await fetchImpl(url, {
        redirect: 'error',
        headers: { 'User-Agent': DEFAULT_UA, 'Accept-Language': 'zh-CN,zh;q=0.9' },
        signal: AbortSignal.timeout(15000)
      });
      if (res.status === 401 || res.status === 403 || res.status === 429) {
        stoppedReason = `rate_limited_${res.status}`;
        results.push({ query: q, status: 'rate_limited', httpStatus: res.status, rawHits: 0, matchedHits: 0, items: [] });
        continue;
      }
      if (!res.ok) {
        consecutiveErrors += 1;
        results.push({ query: q, status: 'http_error', httpStatus: res.status, rawHits: 0, matchedHits: 0, items: [] });
        if (consecutiveErrors >= 3) stoppedReason = `http_${res.status}`;
        continue;
      }
      consecutiveErrors = 0;
      const html = await res.text();
      if (/验证码验证|访问过于频繁|正在验证您是否是真人|验证您是真人|<title>[^<]*(?:安全验证|请稍候|Just a moment)/i.test(html)) {
        stoppedReason = 'challenge';
        results.push({ query: q, status: 'challenge', httpStatus: res.status, rawHits: 0, matchedHits: 0, items: [] });
        continue;
      }
      if (/account\/login|请先登录/i.test(html) && !html.includes('/question/')) {
        stoppedReason = 'login_wall';
        results.push({ query: q, status: 'login_wall', httpStatus: res.status, rawHits: 0, matchedHits: 0, items: [] });
        continue;
      }
      const parsed = parseSearchResultHtml(html, q);
      const needle = q.toLowerCase().replace(/\s+/g, '');
      const matched = exact
        ? parsed.filter((row) => row.title.toLowerCase().replace(/\s+/g, '').includes(needle))
        : parsed;
      results.push({
        query: q,
        status: matched.length ? 'ok' : parsed.length ? 'empty_after_exact'
          : /没有(?:找到|相关)|暂无(?:相关|结果)|未找到|无匹配|no results/i.test(html) ? 'empty' : 'parse_error',
        httpStatus: res.status,
        rawHits: parsed.length,
        matchedHits: matched.length,
        items: matched.slice(0, limit).map(({ id, date, replies, followers, views, title }) => ({
          id, date, replies, followers, views, title
        }))
      });
    } catch (err) {
      consecutiveErrors += 1;
      results.push({ query: q, status: 'error', error: err.message, httpStatus: null, rawHits: 0, matchedHits: 0, items: [] });
      if (consecutiveErrors >= 3) stoppedReason = `network_error:${err.message}`;
    }
  }
  return { layer: 'probe_page1', exact, stoppedReason, results };
}

async function runProbe(opts) {
  const payload = await probeQueries(opts);
  if (payload.stoppedReason || payload.results.some(r => r.status === 'parse_error')) process.exitCode = 1;
  if (opts.json) {
    process.stdout.write(JSON.stringify(payload) + '\n');
    return;
  }
  for (const r of payload.results) {
    process.stdout.write(`=== ${r.query} [${r.status}] http=${r.httpStatus ?? '-'} raw=${r.rawHits} matched=${r.matchedHits}\n`);
    for (const it of r.items) {
      process.stdout.write(`  ${it.id} ${it.date} r=${it.replies} f=${it.followers} v=${it.views} ${it.title}\n`);
    }
  }
  if (payload.stoppedReason) {
    process.stdout.write(`STOPPED: ${payload.stoppedReason}\n`);
  }
}

async function runSearch(opts) {
  const queries = String(opts.queries || '')
    .split(/[,，]/)
    .map((s) => s.trim())
    .filter(Boolean);
  if (queries.length === 0) {
    throw new Error('search 需要 --queries 参数（逗号分隔关键词）');
  }
  const pages = Math.max(1, Math.min(20, Number(opts.pages) || 5));
  const maxItems = Math.max(10, Number(opts['max-items']) || 800);
  const delayMs = Math.max(0, Number(opts.delay) || 150);
  const yearFilter = opts.years
    ? new Set(String(opts.years).split(/[,，]/).map((s) => s.trim()).filter(Boolean))
    : null;

  const itemsMap = new Map();
  let requestsMade = 0;
  let consecutiveErrors = 0;
  let circuitBroken = false;
  let stoppedReason = 'completed';

  outer: for (const kw of queries) {
    for (let page = 1; page <= pages; page += 1) {
      const url = `${BASE_URL}/esearch/ajax/search_result_v2/?q=${encodeURIComponent(kw)}&search_type=questions&time_filter=all&page=${page}`;
      requestsMade += 1;
      try {
        const res = await fetch(url, {
          redirect: 'error', headers: { 'User-Agent': DEFAULT_UA, 'Accept-Language': 'zh-CN,zh;q=0.9' },
          signal: AbortSignal.timeout(15000)
        });
        if (res.status === 403 || res.status === 429) {
          circuitBroken = true;
          stoppedReason = `rate_limited_${res.status}`;
          break outer;
        }
        if (!res.ok) {
          consecutiveErrors += 1;
          if (consecutiveErrors >= 3) {
            circuitBroken = true;
            stoppedReason = `http_${res.status}`;
            break outer;
          }
          break;
        }
        consecutiveErrors = 0;
        const html = await res.text();
        const parsed = parseSearchResultHtml(html, kw);
        if (parsed.length === 0) break;

        for (const row of parsed) {
          if (yearFilter && !yearFilter.has(row.date.slice(0, 4))) continue;
          if (!itemsMap.has(row.id)) {
            itemsMap.set(row.id, row);
          } else {
            const ex = itemsMap.get(row.id);
            if (!ex.keywords.includes(kw)) ex.keywords.push(kw);
          }
          if (itemsMap.size >= maxItems) {
            stoppedReason = 'max_items_reached';
            break outer;
          }
        }
      } catch (err) {
        consecutiveErrors += 1;
        if (consecutiveErrors >= 3) {
          circuitBroken = true;
          stoppedReason = `network_error:${err.message}`;
          break outer;
        }
        break;
      }
      if (delayMs > 0) await sleep(jitter(delayMs));
    }
  }

  const items = Array.from(itemsMap.values());
  const byYear = {};
  for (const it of items) {
    const y = it.date.slice(0, 4);
    byYear[y] = (byYear[y] || 0) + 1;
  }

  const payload = {
    layer: 'L1_index',
    generatedAt: new Date().toISOString(),
    queries,
    pagesPerQuery: pages,
    requestsMade,
    circuitBroken,
    stoppedReason,
    total: items.length,
    byYear,
    items
  };

  if (opts.out) {
    const outPath = path.resolve(opts.out);
    fs.mkdirSync(path.dirname(outPath), { recursive: true });
    fs.writeFileSync(outPath, JSON.stringify(payload, null, 2), 'utf8');
  }

  process.stdout.write(
    `L1 索引完成：共去重 ${items.length} 篇（请求 ${requestsMade} 次，状态：${stoppedReason}）\n年份分布：${JSON.stringify(byYear)}\n`
  );
  if (opts.out) {
    process.stdout.write(`已保存：${path.resolve(opts.out)}\n`);
  }
}

async function runEnrich(opts) {
  if (!opts.in) {
    throw new Error('enrich 需要 --in 参数指向 L1 索引 JSON 文件');
  }
  const inPath = path.resolve(opts.in);
  const raw = JSON.parse(fs.readFileSync(inPath, 'utf8'));
  const allItems = Array.isArray(raw.items) ? raw.items : Array.isArray(raw) ? raw : [];

  const yearFilter = opts.years
    ? new Set(String(opts.years).split(/[,，]/).map((s) => s.trim()).filter(Boolean))
    : null;
  const maxFetch = Math.max(1, Number(opts.max) || 150);
  const concurrency = Math.max(1, Math.min(8, Number(opts.concurrency) || 5));
  const delayMs = Math.max(50, Number(opts.delay) || 200);
  const lowReplyMax = Math.max(0, Number(opts['low-reply-max']) || 15);
  const topCount = Math.max(2, Number(opts.top) || 15);

  const candidates = allItems.filter((it) =>
    !yearFilter ? true : yearFilter.has((it.date || '').slice(0, 4))
  );

  // 分层预选 L2 抓取目标（默认 50% 高回复热议 + 50% 低回复高关注率/新帖），避免小预算时全被高回复占满
  const targets = selectL2Targets(candidates, {
    maxFetch,
    lowReplyThreshold: lowReplyMax,
    lowReplyShare: 0.5
  });
  const enriched = [];
  let fetchSuccess = 0;
  let fetchFailed = 0;
  let circuitBroken = false;
  let stoppedReason = 'completed';

  for (let i = 0; i < targets.length; i += concurrency) {
    if (circuitBroken) break;
    const batch = targets.slice(i, i + concurrency);
    const batchResults = await Promise.all(
      batch.map(async (item) => {
        try {
          if (!/^https:\/\/www\.wearesellers\.com\/question\/\d+$/.test(item.url)) return { item, failed: true, reason: 'invalid_url' };
          const res = await fetch(item.url, {
            redirect: 'error', headers: { 'User-Agent': DEFAULT_UA, 'Accept-Language': 'zh-CN,zh;q=0.9' },
            signal: AbortSignal.timeout(15000)
          });
          if (res.status === 403 || res.status === 429) {
            return { item, blocked: true, status: res.status };
          }
          if (!res.ok) {
            return { item, failed: true, status: res.status };
          }
          const html = await res.text();
          const parsed = parseQuestionStaticHtml(html);
          if (!parsed.ok) {
            return { item, failed: true, reason: parsed.reason };
          }
          return { item, ok: true, parsed };
        } catch (err) {
          return { item, failed: true, reason: err.message };
        }
      })
    );

    for (const r of batchResults) {
      if (r.blocked) {
        fetchFailed += 1;
        circuitBroken = true;
        stoppedReason = `rate_limited_${r.status}`;
        continue;
      }
      if (r.failed) {
        fetchFailed += 1;
        continue;
      }
      fetchSuccess += 1;
      const merged = {
        ...r.item,
        opBody: r.parsed.opBody,
        bodyLength: r.parsed.bodyLength,
        repliesOnPage: r.parsed.repliesOnPage
      };
      const scored = scorePostQuality(merged, { lowReplyThreshold: lowReplyMax });
      enriched.push({
        ...merged,
        opExcerpt: merged.opBody.slice(0, 280),
        qualityScore: scored.qualityScore,
        isHiddenGem: scored.isHiddenGem,
        signals: scored.signals
      });
    }

    if (!circuitBroken && i + concurrency < targets.length) {
      await sleep(jitter(delayMs));
    }
  }

  const selection = buildBalancedSelection(enriched, {
    total: topCount,
    hiddenGemRatio: 0.4,
    lowReplyThreshold: lowReplyMax
  });

  const payload = {
    layer: 'L2_static_enriched',
    generatedAt: new Date().toISOString(),
    sourceIndex: inPath,
    coverage: {
      l1IndexedTotal: allItems.length,
      filteredCandidates: candidates.length,
      l2Attempted: targets.length,
      l2StaticFetched: fetchSuccess,
      l2Failed: fetchFailed,
      circuitBroken,
      stoppedReason
    },
    lowReplyThreshold: lowReplyMax,
    hiddenGemCount: enriched.filter((x) => x.isHiddenGem).length,
    recommendedL3: selection.recommendedL3.map(({ opBody, ...rest }) => rest),
    hotTop: selection.hotTop.slice(0, 15).map(({ opBody, ...rest }) => rest),
    hiddenGemTop: selection.hiddenGemTop.slice(0, 15).map(({ opBody, ...rest }) => rest),
    items: enriched
  };

  if (opts.out) {
    const outPath = path.resolve(opts.out);
    fs.mkdirSync(path.dirname(outPath), { recursive: true });
    fs.writeFileSync(outPath, JSON.stringify(payload, null, 2), 'utf8');
  }

  process.stdout.write(
    `L2 静态正文扫描完成：L1索引 ${allItems.length} 篇 → 筛选候选 ${candidates.length} 篇 → 成功读取主帖正文 ${fetchSuccess} 篇（失败 ${fetchFailed}，熔断：${circuitBroken}）\n`
  );
  process.stdout.write(`命中低回复高干货遗珠（回复≤${lowReplyMax}）：${payload.hiddenGemCount} 篇\n\n`);

  process.stdout.write(`=== 推荐进入 L3 登录态精读清单（共 ${selection.recommendedL3.length} 篇：热议 + 遗珠均衡抽样）===\n`);
  for (const row of selection.recommendedL3) {
    const tag = row.bucket === 'hidden_gem' ? '[遗珠]' : '[热议]';
    process.stdout.write(
      `${tag} 分数:${row.qualityScore} | ${row.date} | ${row.replies}回复/${row.followers}关注/${row.views}浏览 | 正文${row.bodyLength}字 | ${row.url} | ${row.title}\n`
    );
  }
  if (opts.out) {
    process.stdout.write(`\n已保存完整打分结果：${path.resolve(opts.out)}\n`);
  }
}

async function main() {
  const { command, opts } = parseCliArgs(process.argv.slice(2));
  if (!command || command === '--help' || command === '-h' || opts.help) {
    printHelp();
    return;
  }
  // Read the invoked client's overlay, not the real path behind a symlink.
  if (['probe','survey','search','enrich'].includes(command)) {
    const policy = path.resolve(path.dirname(process.argv[1]), '../references/site-patterns/wearesellers.com.md');
    checkSellerPolicy(fs.readFileSync(policy, 'utf8'));
  }
  if (['survey', 'survey-js', 'comments-js', 'expand-js'].includes(command)) {
    const parsers = [decodeHtmlEntities, stripHtml, extractBalancedDivByMarker, parseSearchResultHtml, parseQuestionStaticHtml];
    process.stdout.write(await runSurvey(command, opts, parsers) + '\n');
  } else if (command === 'probe') {
    await runProbe(opts);
  } else if (command === 'search') {
    await runSearch(opts);
  } else if (command === 'enrich') {
    await runEnrich(opts);
  } else {
    throw new Error(`未知子命令：${command}（使用 --help 查看命令）`);
  }
}

if (isDirectRun(import.meta.url)) {
  main().catch((err) => {
    process.stderr.write(`Error: ${err.message}\n`);
    process.exit(1);
  });
}
