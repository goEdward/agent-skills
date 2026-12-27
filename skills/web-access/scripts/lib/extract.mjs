// Parse HTML without executing scripts or resolving external resources.
import { parse, decodeHTML } from './vendor/html.mjs';
import { redactUrl } from '../url-safety.mjs';

export function decodeHtmlEntities(value) {
  return decodeHTML(String(value ?? '')).replaceAll('\u00a0', ' ');
}
const skip = new Set('script style svg template iframe noscript nav head'.split(' '));
const blocks = new Set(
  'p div article section main header footer aside ul ol dl dt dd hr figure figcaption blockquote li address details summary'.split(
    ' ',
  ),
);
const attr = (n, key) => n.attrs?.find((a) => a.name === key)?.value;
const clean = (s) => s.replace(/\s+/g, ' ').trim();
const children = (n) => n.childNodes || [];
function visible(n) {
  return (
    !skip.has(n.tagName) &&
    !/(?:^|;)\s*(?:display\s*:\s*none|visibility\s*:\s*hidden)\s*(?:!\s*important\s*)?(?:;|$)/i.test(attr(n, 'style') || '') &&
    attr(n, 'hidden') === undefined &&
    attr(n, 'aria-hidden') !== 'true' &&
    attr(n, 'role') !== 'navigation'
  );
}
function text(n) {
  if (n.nodeName === '#text') return n.value;
  if (n.tagName === 'br') return '\n';
  return children(n).filter(visible).map(text).join('');
}
function markdownLink(href, base) {
  if (!href) return '';
  try {
    const u = new URL(href, base);
    if (!/^https?:$/.test(u.protocol)) return '';
    return redactUrl(u.href).replaceAll('(', '%28').replaceAll(')', '%29');
  } catch {
    return '';
  }
}
function inline(n, base) {
  if (!visible(n)) return '';
  if (n.nodeName === '#text') return n.value;
  if (n.tagName === 'br') return ' ';
  if (n.tagName === 'img') return attr(n, 'alt') || '';
  const value = children(n)
    .map((c) => inline(c, base))
    .join('');
  if (n.tagName === 'a') {
    const url = markdownLink(attr(n, 'href'), base);
    const label = clean(value).replace(/(?:https?|ftp|file):\/\/[^\s]+/gi, raw => redactUrl(raw));
    return url ? '[' + (label || url) + '](' + url + ')' : label;
  }
  if (n.tagName === 'code') return '`' + value + '`';
  return blocks.has(n.tagName) ? ' ' + value + ' ' : value;
}

function tableLines(node, base, warnings) {
  const rows = [];
  let width = 0;
  const spans = new Map();
  const line = (cells) => '| ' + Array.from({ length: width }, (_, i) => cells[i] || '').join(' | ') + ' |';
  function visit(n) {
    if (!visible(n) || (n !== node && n.tagName === 'table')) return;
    if (n.tagName !== 'tr') return children(n).forEach(visit);
    const row = [];
    let i = 0;
    for (const cell of children(n).filter((c) => visible(c) && ['th', 'td'].includes(c.tagName))) {
      while (spans.get(i) > rows.length) i++;
      const cols = Math.min(1000, Math.max(1, parseInt(attr(cell, 'colspan')) || 1));
      const count = Math.max(1, parseInt(attr(cell, 'rowspan')) || 1);
      if (cols > 1 || count > 1) warnings.add('merged_cells_anchor_only');
      if (i + cols > 1000) throw Error('Table exceeds column budget');
      row[i] = clean(inline(cell, base)).replaceAll('|', '\\|');
      for (let j = 0; j < cols; j++) spans.set(i++, rows.length + count);
    }
    width = Math.max(width, i);
    if (width * (rows.length + 1) > 250000) throw Error('Table exceeds cell budget');
    rows.push(row);
  }
  visit(node);
  if (!width) return [];
  return [line(rows[0]), line(Array(width).fill('---')), ...rows.slice(1).map(line)];
}

export function extractDocument(raw, contentType = 'text/html', base, { whole = false } = {}) {
  const lines = [],
    sections = [],
    tables = [],
    warnings = new Set();
  const source = String(raw ?? '');
  if (!/html/i.test(contentType)) {
    return { title: '', lines: source.replace(/\r\n?/g, '\n').split('\n'), sections, tables, warnings: [] };
  }
  const doc = parse(source);
  const nodes = [];
  function index(n, depth) {
    if (depth > 300 || nodes.length >= 200000) throw Error('HTML exceeds structure budget');
    nodes.push(n);
    for (const c of children(n)) index(c, depth + 1);
  }
  index(doc, 0);
  const title = clean(text(nodes.find((n) => n.tagName === 'title') || {}));
  const baseHref = attr(nodes.find((n) => n.tagName === 'base' && attr(n, 'href')) || {}, 'href');
  if (baseHref) base = URL.parse(baseHref, base)?.href ?? base;
  const body = nodes.find((n) => n.tagName === 'body') || doc;
  function inBody(n) {
    for (let p = n; p; p = p.parentNode) {
      if (!visible(p)) return false;
      if (p === body) return true;
    }
    return false;
  }
  const main = nodes.filter((n) => (n.tagName === 'main' || attr(n, 'role') === 'main') && inBody(n));
  const articles = nodes.filter((n) => n.tagName === 'article' && inBody(n));
  const preferred = main.length === 1 ? main[0] : articles.length === 1 ? articles[0] : null;
  const root = !whole && preferred && clean(text(preferred)) ? preferred : body;
  let buffer = '';
  function flush() {
    const value = clean(buffer);
    if (value) lines.push(value);
    buffer = '';
  }
  function walk(n) {
    if (!visible(n)) return;
    const tag = n.tagName;
    if (n.nodeName === '#text' || ['a', 'code', 'img'].includes(tag)) {
      buffer += inline(n, base);
    } else if (/^h[1-6]$/.test(tag)) {
      flush();
      const level = Number(tag[1]);
      const heading = clean(inline(n, base));
      sections.push({ id: sections.length + 1, level, heading, start: lines.length });
      lines.push('#'.repeat(level) + ' ' + heading);
    } else if (tag === 'table') {
      flush();
      if (
        children(n).some(
          (c) =>
            c.tagName === 'tbody' &&
            children(c).some((row) =>
              children(row).some((cell) => children(cell).some((x) => x.tagName === 'table')),
            ),
        )
      )
        warnings.add('nested_table_flattened');
      const rows = tableLines(n, base, warnings);
      const caption = children(n).find((c) => c.tagName === 'caption');
      const start = lines.length;
      if (caption) lines.push(clean(text(caption)));
      for (const row of rows) lines.push(row);
      tables.push({ start, end: lines.length });
    } else if (tag === 'pre') {
      flush();
      const code = text(n);
      let len = 3;
      for (const m of code.matchAll(/`+/g)) len = Math.max(len, m[0].length + 1);
      const fence = '`'.repeat(len);
      lines.push(fence);
      for (const line of code.split('\n')) lines.push(line);
      lines.push(fence);
    } else {
      const block = blocks.has(tag) || tag === 'br';
      if (block) flush();
      if (tag === 'li') buffer = '- ';
      for (const c of children(n)) walk(c);
      if (block) flush();
    }
  }
  walk(root);
  flush();
  const stack = [];
  for (const section of sections) {
    while (stack.length && stack.at(-1).level >= section.level) stack.pop().end = section.start;
    stack.push(section);
  }
  for (const section of stack) section.end = lines.length;
  return {
    title,
    lines,
    sections,
    tables,
    warnings: [...warnings],
    scope: root === body ? 'body' : root.tagName,
  };
}

// Retain the historical plain-text helper for callers importing it directly.
export function extractCleanText(raw, type = 'text/html') {
  const { title, lines } = extractDocument(raw, type);
  const plain = lines.map((l) => l.replace(/^#{1,6} /, ''));
  return { title, lines: plain.filter((l, i) => l && (l !== plain[i - 1] || l.startsWith('|'))) };
}

export function pageIssue(status, doc) {
  if (status === 206) return 'partial_response';
  if (status < 200 || status >= 300) return 'HTTP ' + status;
  const sample = doc.lines.slice(0, 10).join('\n').trim();
  if (!doc.lines.some((l) => l.trim())) return 'empty';
  if (/^(?:just a moment|verify you are human|access denied|请稍候|安全验证|人机验证)/i.test(doc.title))
    return 'possible_access_wall';
  if (
    doc.lines.length < 20 &&
    sample.length < 1200 &&
    /^(?:#+\s*)?(?:please (?:enable javascript|sign in|log in)|verify you are human|just a moment|access denied|请稍候|正在验证您是否是真人|验证您是真人|请先登录|请登录后|人机验证|安全验证|登录后(?:方可|才可|才能|可)?(?:阅读|查看))/im.test(
      sample,
    )
  )
    return 'possible_access_wall';
  // Require a missing-page title and heading, not a mention of HTTP 404 in documentation.
  const missingPage = /^(?:404\s*[-:–—]?\s*)?(?:page not found|页面不存在|找不到页面)$/i;
  if (missingPage.test(doc.title?.trim()) && doc.lines.slice(0, 10).some(line =>
    line.startsWith('# ') && missingPage.test(line.slice(2).trim())))
    return 'possible_not_found';
  // A title and a loading placeholder alone do not establish a login failure.
  if (doc.lines.length <= 3 && sample.length < 300) {
    const body = doc.lines.map(line => line.replace(/^#+\s*/, '').trim()).filter(Boolean);
    if (body.every(line => line === doc.title?.trim() || /^(?:loading|正在加载|加载中|请稍等)[.。…\s]*$/i.test(line)))
      return 'possible_shell';
  }
  return null;
}
