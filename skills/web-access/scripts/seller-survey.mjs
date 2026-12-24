// Node transport and offline Browser MCP / CDP expression generator. No browser state on disk.
import { evaluatePost, balanced, clipEvidence, boundedReport, survey, discussion } from './seller-evidence.mjs';
import { beginRequest, finishRequest, defaultCacheDir, cachePathFor, prepareCache, readCache, writeCache, invalidateCache } from './lib/cache.mjs';

const budgets = {
  quick: [150, 12, 4, 8000, 16000],
  normal: [600, 30, 8, 10000, 21000],
  deep: [2500, 80, 15, 20000, 45000],
  large: [4000, 160, 30, 30000, 60000],
};
const SURVEY_CACHE_TTL_MS = 30 * 60 * 1000;
const DEFAULT_UA =
  'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/136.0.0.0 Safari/537.36';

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
  let since = '';
  if (opts.since !== undefined) {
    if (opts.since === true || !/^\d{4}(?:-\d{2}(?:-\d{2})?)?$/.test(String(opts.since)))
      throw Error('Invalid --since (expected YYYY, YYYY-MM, or YYYY-MM-DD)');
    since = String(opts.since);
    const day = since + (since.length === 4 ? '-01-01' : since.length === 7 ? '-01' : '');
    if (!Number.isFinite(Date.parse(day)) || new Date(day).toISOString().slice(0, 10) !== day)
      throw Error('Invalid --since (calendar date)');
  }
  const limit = integer('max-items', budget[0], 1, 5000);
  const totalBudgetMs = integer('budget-ms', budget[4], 5000, 120000);
  const indexBudgetMs = opts['budget-ms'] ? Math.floor(totalBudgetMs * 0.48) : budget[3];
  return { queries, terms, must, exactAny: Boolean(opts['exact-any']), exclude, skip, since, year: new Date().getFullYear(),
    start: integer('start-page', 1, 1, 200),
    pages: integer('pages', Math.min(20, Math.ceil(limit / (queries.length * 10))), 1, 20),
    limit, depth: integer('max', budget[1], 1, 300),
    top: integer('top', budget[2], 1, 50), concurrency: integer('concurrency', 2, 1, 3),
    delay: integer('delay', 250, 200, 5000), offset: integer('offset', 0, 0, 10000),
    indexBudgetMs, totalBudgetMs };
}

export function expandCommentsExpression() {
  return `()=>{if(!/^https:\\/\\/(www\\.)?wearesellers\\.com$/.test(location.origin))throw Error('Wrong origin');let c=0;for(const r of document.querySelectorAll('div.aw-item[id^="answer_list_"]')){const b=r.querySelector('.aw-add-comment');const n=+((/(\\d+)/.exec(b?.textContent||'')||[])[1]||0);const l=(r.querySelectorAll?.('.aw-comment-list li')||[]).length;if(b&&n>l){b.click();c++}}return{clicked:c}}`;
}

export function slimCommentsExpression(maxChars = 420, offset = 0, limit = 0) {
  const c = Number.isInteger(maxChars) && maxChars >= 80 && maxChars <= 2000 ? maxChars : 420;
  const off = Number.isInteger(offset) && offset >= 0 ? offset : 0;
  const lim = Number.isInteger(limit) && limit > 0 ? limit : 0;
  return `async()=>{if(!/^https:\\/\\/(www\\.)?wearesellers\\.com$/.test(location.origin))throw Error('Wrong origin');const p=(/^\\/question\\/(\\d+)/.exec(location.pathname)||[])[1];if(!p)throw Error('Open a question first');const vr=/检测|认证|服务商|会计|税务|律所|代理|咨询|欧税通|跨信通|加v|微信|\\b1[3-9]\\d{9}\\b/i,dr=/\\d{4}-\\d{2}-\\d{2}(?:\\s+\\d{2}:\\d{2})?/,pd=s=>{const m=/\\d{4}-\\d{2}-\\d{2}/.exec(s||'');return m?Date.parse(m[0]):NaN},g=(e,s)=>(e?.querySelector?.(s)?.textContent||'').replace(/\\s+/g,' ').trim(),dt=(e,s)=>{const ns=e?.querySelectorAll?[...e.querySelectorAll(s)]:[];if(!ns.length&&e?.querySelector){const o=e.querySelector(s)||e.querySelector('time,.aw-text-color-999');if(o)ns.push(o)}for(const n of ns){const m=dr.exec((n.textContent||'').replace(/\\s+/g,' ').trim());if(m)return m[0]}return''},un='.aw-user-name',t=e=>{if(!e)return'';const x=e.cloneNode(true);x.querySelectorAll('script,style,form,button,.aw-comment-box,'+un+',.aw-signature,.aw-comment-actions,.pull-right').forEach(n=>n.remove());return(x.textContent||'').replace(/\\s+/g,' ').trim()},cut=x=>x.slice(0,${c}),cb=l=>{const d=l.querySelector?.('.aw-comment-txt,.aw-comment-content');if(d)return d;const ps=l.querySelectorAll?[...l.querySelectorAll('p')]:[];for(let i=ps.length-1;i>=0;i--){if(!ps[i].querySelector?.('.pull-right')&&!ps[i].querySelector?.(un))return ps[i]}return l},s=new Set(),a=[];let u=0;for(const r of document.querySelectorAll('div.aw-item[id^="answer_list_"]')){const i=r.id.slice(12),b=t(r.querySelector('.markitup-box')),m=dt(r,'.mod-footer .text-color-999.pull-right,.mod-footer .text-color-999,time,.aw-text-color-999'),ad=pd(m),au=g(r,un).slice(0,24),sg=g(r,'.aw-signature,.aw-user-intro,.mod-head .text-color-999'),n=+((/(\\d+)/.exec(g(r,'.aw-add-comment'))||[])[1]||0),cs=[],ls=r.querySelectorAll('.aw-comment-list li');if(n>ls.length)u+=n-ls.length;for(const l of ls){const ct=t(cb(l)),id=l.id||l.getAttribute?.('data-id')||'',cm=dt(l,'time,.aw-text-color-999,.text-color-999,p.clearfix span,span'),ca=g(l,un),cd=pd(cm),k=i+'|'+(id||JSON.stringify([cm,ca,ct]));if(ct&&!s.has(k)){s.add(k);const o={id,text:cut(ct),author:ca};if(ct!=o.text)o.truncated=1;if(cm)o.time=cm;if(vr.test(ca+' '+g(l,'.aw-signature,.aw-user-intro')))o.v=1;if(cd-ad>=2592e6)o.f=1;cs.push(o)}}if(b&&!s.has('a|'+i)){s.add('a|'+i);const ao={id:i,time:m,text:cut(b),comments:cs};if(b!=ao.text)ao.truncated=1;if(au)ao.author=au;if(vr.test(au+' '+sg))ao.v=1;a.push(ao)}}const od=dt(document,'.aw-question-detail .meta .text-color-999,.aw-question-detail .meta time'),rn=+((/(\\d+)\\s*个回复/.exec(g(document,'.aw-mod.aw-question-comment .mod-head h2'))||[])[1]||0),sl=${lim}?a.slice(${off},${off}+${lim}):a.slice(${off}),o={post:p,op:cut(t(document.querySelector('.content.markitup-box'))),answer:sl.length,comment:sl.reduce((x,y)=>x+y.comments.length,0),unexpandedComments:u,scope:'loaded DOM only',answers:sl};if(od)o.opDate=od;if(rn)o.replies=rn;if(${lim}&&${off}+${lim}<a.length){o.totalAnswers=a.length;o.next=${off}+${lim}}return o}`;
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

export async function runSurvey(command, opts, parsers, fetchImpl) {
  if (command === 'expand-js') {
    const fn = expandCommentsExpression();
    if (opts.cdp) return '(' + fn + ')()';
    return 'eval "' + fn.replaceAll('"', '\\"') + '"';
  }
  if (command === 'comments-js' && opts.slim) {
    const mc = opts['max-chars'] ? Number(opts['max-chars']) : 420;
    const off = opts.offset !== undefined ? Number(opts.offset) : 0;
    const lim = opts.limit !== undefined ? Number(opts.limit) : 0;
    const fn = slimCommentsExpression(mc, off, lim);
    if (opts.cdp) return '(' + fn + ')()';
    return 'eval "' + fn.replaceAll('"', '\\"') + '"';
  }
  const options = plan(opts);
  if (command !== 'survey') {
    const fn = browserExpression(options, parsers, command === 'comments-js');
    if (opts.cdp) return '(' + fn + ')()';
    // Browser MCP preserves backslashes in eval and only unescapes the outer delimiter.
    return 'eval "' + fn.replaceAll('"', '\\"') + '"';
  }
  if (!fetchImpl) throw Error('Browser only: use survey-js');
  const useCache = !opts['no-cache'];
  const cacheDir = typeof opts['cache-dir'] === 'string' ? opts['cache-dir'] : defaultCacheDir();
  const cacheReady = useCache && prepareCache(cacheDir);
  const refresh = Boolean(opts.refresh);
  const get = async reqPath => {
    const url = 'https://www.wearesellers.com' + reqPath;
    const cacheablePath = cacheReady && /^\/question\/\d+$/.test(reqPath);
    const cacheFile = cacheablePath ? cachePathFor('wearesellers:' + url, cacheDir) : null;
    if (cacheFile) {
      const cached = !refresh && readCache(cacheFile, SURVEY_CACHE_TTL_MS);
      if (cached && cached.url === url && typeof cached.html === 'string') {
        return { ok: true, status: 200, redirected: false, text: async () => cached.html };
      }
    }
    const token = cacheFile && beginRequest(cacheFile);
    try {
      if (cacheFile && refresh) invalidateCache(cacheFile, token);
      const res = await fetchImpl(url, {
        redirect: 'error',
        signal: AbortSignal.timeout(12000),
        headers: { 'User-Agent': DEFAULT_UA, 'Accept-Language': 'zh-CN,zh;q=0.9' },
      });
      if (cacheFile && res.ok && !res.redirected && typeof res.headers?.get === 'function') {
        const html = await res.text();
        const cacheControl = res.headers.get('cache-control') || '';
        const hasSetCookie = typeof res.headers.has === 'function'
          ? res.headers.has('set-cookie')
          : Boolean(res.headers.get('set-cookie'));
        const privateHeader = /no-store|private|no-cache/i.test(cacheControl) || hasSetCookie || res.headers.get('vary') || res.status === 206 || res.headers.get('content-range');
        const isLoginWall =
          (/account\/login|请先登录/i.test(html) && !html.includes('aw-question-detail') && !html.includes('markitup-box')) ||
          /\blogin_wall\b/i.test(html);
        const isChallenge =
          /验证码验证|访问过于频繁|正在验证您是否是真人|验证您是真人|<title>[^<]*(?:登录|安全验证|请稍候|Just a moment)/i.test(html);
        if (!privateHeader && !isLoginWall && !isChallenge) {
          writeCache(cacheFile, { url, html }, SURVEY_CACHE_TTL_MS, token);
        } else if (!refresh) {
          invalidateCache(cacheFile, token);
        }
        return { ok: res.ok, status: res.status, redirected: res.redirected, text: async () => html };
      }
      return res;
    } finally { finishRequest(cacheFile, token); }
  };
  return JSON.stringify(await survey(options, get, parsers.at(-2), parsers.at(-1)));
}
