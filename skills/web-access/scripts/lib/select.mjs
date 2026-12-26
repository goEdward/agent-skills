import { redactUrl } from '../url-safety.mjs';

function matchLines(lines, pattern, context = 1) {
  const regex = pattern instanceof RegExp ? pattern : new RegExp(pattern, 'i');
  const out = [];
  let hits = 0,
    last = -1;
  for (let i = 0; i < lines.length; i++) {
    regex.lastIndex = 0;
    if (!regex.test(lines[i])) continue;
    hits++;
    const first = Math.max(0, i - context, last + 1);
    if (last >= 0 && first > last + 1) out.push('---');
    for (let j = first; j <= Math.min(lines.length - 1, i + context); j++) {
      out.push('[' + (j + 1) + '] ' + lines[j]);
      last = j;
    }
  }
  return { hits, out };
}
export function filterLinesWithContext(...args) {
  return matchLines(...args).out;
}
export function selectPage(record, options = {}) {
  const { section, tables, outline, match, context = 1, maxChars = 8000, offset = 0 } = options;
  if (![maxChars, offset, context].every((n) => Number.isSafeInteger(n) && n >= 0) || maxChars === 0)
    throw Error('Invalid selection limits');
  if (outline && (section || tables || match)) throw Error('Use --outline separately');
  let { lines, sections } = record;
  const range = section ? sections[Number(section) - 1] : { start: 0, end: lines.length };
  if (!range) throw Error('Unknown section');
  if (outline) lines = sections.map((s) => '[' + s.id + '] ' + '  '.repeat(s.level - 1) + s.heading);
  else if (tables)
    lines = record.tables
      .filter((t) => t.start >= range.start && t.start < range.end)
      .flatMap((t) => lines.slice(t.start, t.end));
  else if (section) lines = lines.slice(range.start, range.end);
  const { hits, out } = match ? matchLines(lines, match, context) : { hits: lines.length, out: lines };
  const joined = out.join('\n');
  let end = offset + maxChars;
  // A continuation must not split a surrogate pair in text mode.
  if (end < joined.length && /[\uD800-\uDBFF]/.test(joined[end - 1])) end += maxChars === 1 ? 1 : -1;
  return {
    url: redactUrl(record.url),
    status: record.status,
    title: record.title,
    fetchedAt: record.fetchedAt,
    issue: record.issue,
    warnings: match && !hits && !record.issue ? [...(record.warnings || []), 'no_match'] : record.warnings,
    scope: record.scope,
    totalLines: record.lines.length,
    sectionCount: sections.length,
    tableCount: record.tables.length,
    matchedLines: hits,
    outputLines: out.length,
    selectedChars: joined.length,
    truncated: end < joined.length || offset > 0,
    nextOffset: end < joined.length ? end : null,
    text: joined.slice(offset, end),
  };
}
