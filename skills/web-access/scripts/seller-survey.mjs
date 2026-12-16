// Node transport and offline Browser MCP / CDP expression generator. No browser state on disk.
import { evaluatePost, balanced, clipEvidence, boundedReport, survey, discussion } from './seller-evidence.mjs';

const budgets = {
  quick: [150, 12, 4],
  normal: [600, 30, 8],
  deep: [2500, 80, 15],
  large: [4000, 160, 30],
};

export function plan(opts) {
  const budget = budgets[opts.mode || 'normal'];
  if (!Array.isArray(budget)) throw Error('Expected quick, normal, deep or large');
  const words = s => [...new Set(String(s || '').split(/[,，]/).map(x => x.trim()).filter(Boolean))];
  const queries = words(opts.queries);
  if (!queries.length || queries.length > 12 || queries.some(q => q.length > 80) || opts.queries === true)
    throw Error('Use --queries with 1–12 short keywords');
  if (opts.must === true) throw Error('Invalid --must');
  const must = words(opts.must).map(g => [...new Set(g.split(/[|｜]/).map(x => x.trim().toLowerCase()).filter(Boolean))]).filter(g => g.length);
  if (must.length > 8 || must.some(g => g.length > 12 || g.some(w => w.length > 80))) throw Error('Invalid --must');
  const splitTokens = s => String(s || '').toLowerCase().split(/[\s,，]+/).map(x => x.trim()).filter(Boolean);
  const terms = [...new Set([...queries.flatMap(splitTokens), ...words(opts.terms).map(t => t.toLowerCase()), ...must.flat()])];
  if (terms.length > 64 || terms.some(t => t.length > 80)) throw Error('Too many terms');
  const integer = (key, fallback, min, max) => {
    const n = Number(opts[key] ?? fallback);
    if (opts[key] === true || !Number.isInteger(n) || n < min || n > max) throw Error('Invalid --' + key);
    return n;
  };
  const exclude = words(opts.exclude).map(t => t.toLowerCase());
  const skip = words(opts.skip);
  if (exclude.length > 20 || exclude.some(t => t.length > 80) || skip.some(id => !/^\d+$/.test(id)))
    throw Error('Invalid --exclude or --skip');
  const limit = integer('max-items', budget[0], 1, 5000);
  return { queries, terms, must, exclude, skip, year: new Date().getFullYear(),
    start: integer('start-page', 1, 1, 200),
    pages: integer('pages', Math.min(20, Math.ceil(limit / (queries.length * 10))), 1, 20),
    limit, depth: integer('max', budget[1], 1, 300),
    top: integer('top', budget[2], 1, 50), concurrency: integer('concurrency', 2, 1, 3),
    delay: integer('delay', 250, 200, 5000), offset: integer('offset', 0, 0, 10000) };
}

export function browserExpression(options, parsers, comments = false) {
  const functions = [evaluatePost, clipEvidence, boundedReport,
    ...(comments ? [discussion] : [...parsers, balanced, survey])];
  const source = functions.map(f => f.toString()).join(' ').replace(/\r?\n\s*/g, ' ');
  const config = 'JSON.parse(decodeURIComponent("' + encodeURIComponent(JSON.stringify(options)) + '"))';
  const run = comments ? 'discussion(document, location.pathname, opts.terms, opts.offset)'
    : "await survey(opts, path => fetch(path, {mode:'same-origin',redirect:'error',signal:AbortSignal.timeout(12000)}), parseSearchResultHtml, parseQuestionStaticHtml)";
  return `async () => { if (!['https://www.wearesellers.com','https://wearesellers.com'].includes(location.origin)) throw Error('Wrong origin'); ${source} const opts=${config}; return ${run}; }`;
}

export async function runSurvey(command, opts, parsers) {
  const options = plan(opts);
  if (command !== 'survey') {
    const fn = browserExpression(options, parsers, command === 'comments-js');
    if (opts.cdp) return '(' + fn + ')()';
    // Browser MCP preserves backslashes in eval and only unescapes the outer delimiter.
    return 'eval "' + fn.replaceAll('"', '\\"') + '"';
  }
  const get = path => fetch('https://www.wearesellers.com' + path, {
    redirect: 'error', signal: AbortSignal.timeout(12000), headers: { 'Accept-Language': 'zh-CN,zh;q=0.9' },
  });
  return JSON.stringify(await survey(options, get, parsers.at(-2), parsers.at(-1)));
}
