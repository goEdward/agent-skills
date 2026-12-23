// Node transport and offline Browser MCP / CDP expression generator. No browser state on disk.
import { evaluatePost, balanced, clipEvidence, boundedReport, survey, discussion } from './seller-evidence.mjs';
import { defaultCacheDir, cachePathFor, prepareCache, readCache, writeCache, invalidateCache } from './lib/cache.mjs';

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
  }
  const limit = integer('max-items', budget[0], 1, 5000);
  const totalBudgetMs = integer('budget-ms', budget[4], 5000, 120000);
  const indexBudgetMs = opts['budget-ms'] ? Math.floor(totalBudgetMs * 0.48) : budget[3];
  return { queries, terms, must, exclude, skip, since, year: new Date().getFullYear(),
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

export function slimCommentsExpression(maxChars = 420) {
  const c = Number.isInteger(maxChars) && maxChars >= 80 && maxChars <= 2000 ? maxChars : 420;
  return `async()=>{if(!/^https:\\/\\/(www\\.)?wearesellers\\.com$/.test(location.origin))throw Error('Wrong origin');const p=(/^\\/question\\/(\\d+)/.exec(location.pathname)||[])[1];if(!p)throw Error('Open a question first');const vr=/检测|认证|服务商|会计|税务|律所|代理|咨询|欧税通|跨信通|加v|微信|\\b1[3-9]\\d{9}\\b/i,pd=s=>{const m=/\\d{4}-\\d{2}-\\d{2}/.exec(s||'');return m?Date.parse(m[0]):NaN},g=(e,s)=>(e?.querySelector?.(s)?.textContent||'').replace(/\\s+/g,' ').trim(),tm='time,.aw-text-color-999',sg='.aw-signature,.aw-user-intro',un='.aw-user-name',t=e=>{if(!e)return'';const x=e.cloneNode(true);x.querySelectorAll('script,style,form,button,.aw-comment-box,'+un+',.aw-signature,.aw-comment-actions').forEach(n=>n.remove());return(x.textContent||'').replace(/\\s+/g,' ').trim().slice(0,${c})},s=new Set(),a=[];let u=0;for(const r of document.querySelectorAll('div.aw-item[id^="answer_list_"]')){const i=r.id.slice(12),b=t(r.querySelector('.markitup-box')),m=g(r,tm).slice(0,32),ad=pd(m),au=g(r,un).slice(0,24),n=+((/(\\d+)/.exec(g(r,'.aw-add-comment'))||[])[1]||0),cs=[],ls=r.querySelectorAll('.aw-comment-list li');if(n>ls.length)u+=n-ls.length;for(const l of ls){const ct=t(l.querySelector('.aw-comment-txt,.aw-comment-content')||l),id=l.id||l.getAttribute?.('data-id')||'',cm=g(l,tm).slice(0,32),ca=g(l,un).slice(0,24),cd=pd(cm),k=i+'|'+(id||ct.slice(0,80));if(ct&&!s.has(k)){s.add(k);const o={id,text:ct};if(cm)o.time=cm;if(vr.test(ca+' '+g(l,sg)))o.v=1;if(cd-ad>=2592e6)o.f=1;cs.push(o)}}if(b&&!s.has('a|'+i)){s.add('a|'+i);const ao={id:i,time:m,text:b,comments:cs};if(au)ao.author=au;if(vr.test(au+' '+g(r,sg)))ao.v=1;a.push(ao)}}return{post:p,op:t(document.querySelector('.content.markitup-box')),answer:a.length,comment:a.reduce((x,y)=>x+y.comments.length,0),unexpandedComments:u,scope:'loaded DOM only',answers:a}}`;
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
  if (command === 'expand-js') {
    const fn = expandCommentsExpression();
    if (opts.cdp) return '(' + fn + ')()';
    return 'eval "' + fn.replaceAll('"', '\\"') + '"';
  }
  if (command === 'comments-js' && opts.slim) {
    const fn = slimCommentsExpression(opts['max-chars'] ? Number(opts['max-chars']) : 420);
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
  const useCache = !opts['no-cache'];
  const cacheDir = typeof opts['cache-dir'] === 'string' ? opts['cache-dir'] : defaultCacheDir();
  const cacheReady = useCache && prepareCache(cacheDir);
  const refresh = Boolean(opts.refresh);
  const get = async reqPath => {
    const url = 'https://www.wearesellers.com' + reqPath;
    const cacheablePath = cacheReady && /^\/question\/\d+$/.test(reqPath);
    const cacheFile = cacheablePath ? cachePathFor('wearesellers:' + url, cacheDir) : null;
    if (cacheFile) {
      const cached = readCache(cacheFile, SURVEY_CACHE_TTL_MS, refresh);
      if (cached && cached.url === url && typeof cached.html === 'string') {
        return { ok: true, status: 200, redirected: false, text: async () => cached.html };
      }
    }
    const res = await fetch(url, {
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
      const privateHeader = /no-store|private/i.test(cacheControl) || hasSetCookie;
      const isLoginWall =
        (/account\/login|请先登录/i.test(html) && !html.includes('aw-question-detail') && !html.includes('markitup-box')) ||
        /\blogin_wall\b/i.test(html);
      const isChallenge =
        /验证码验证|访问过于频繁|正在验证您是否是真人|验证您是真人|<title>[^<]*(?:登录|安全验证|请稍候|Just a moment)/i.test(html);
      if (!privateHeader && !isLoginWall && !isChallenge) {
        writeCache(cacheFile, { url, html }, SURVEY_CACHE_TTL_MS);
      } else if (!refresh) {
        invalidateCache(cacheFile);
      }
      return { ok: res.ok, status: res.status, redirected: res.redirected, text: async () => html };
    }
    return res;
  };
  return JSON.stringify(await survey(options, get, parsers.at(-2), parsers.at(-1)));
}
