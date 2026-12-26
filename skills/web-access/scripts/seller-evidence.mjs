// Pure functions below are shared by Node and the generated same-origin page function.
// Keep them self-contained, with explicit semicolons for the single-line browser transport.
export function evaluatePost(row, terms, year, must = [], coreTerms = []) {
  const title = (row.title || '').toLowerCase();
  const body = (row.opBody || '').toLowerCase();
  const text = body ? title + '\n' + body : title;
  const has = (s, w) => {
    if (!w) return false;
    if (!/^\d|\d$/.test(w)) return s.includes(w);
    let i = -1;
    while ((i = s.indexOf(w, i + 1)) >= 0) {
      const pre = i > 0 ? s[i - 1] : '';
      const post = i + w.length < s.length ? s[i + w.length] : '';
      if ((!/^\d/.test(w) || !/\d/.test(pre)) && (!/\d$/.test(w) || !/\d/.test(post))) return true;
    }
    return false;
  };
  const hits = terms.filter(t => has(title, t) || has(body, t));
  const titleHits = hits.filter(t => has(title, t)).length;
  const mustAll = must.filter(g => g.some(w => has(text, w))).length;
  const mustPass = !must.length || mustAll === must.length;
  const coreHit = !coreTerms.length || coreTerms.some(w => has(text, w));
  const denom = Math.min(4, Math.max(1, terms.length));
  const bodyCov = Math.min(1, hits.length / denom);
  const titleCov = Math.min(1, titleHits / Math.min(2, denom));
  let relevance = 0;
  if (must.length) {
    if (mustAll) {
      const mustCov = mustAll / must.length;
      relevance = mustPass ? Math.min(1, .65 * mustCov + .2 * titleCov + .15 * bodyCov) : Math.min(.55, .45 * mustCov + .1 * titleCov);
    }
  } else if (hits.length) {
    relevance = Math.min(1, .45 * titleCov + .55 * bodyCov);
    if (!coreHit) relevance = Math.min(.15, relevance * .2);
  }
  const views = Math.max(0, Number(row.views) || 0);
  const followers = Math.max(0, Number(row.followers) || 0);
  const replies = Math.max(0, Number(row.replies) || 0);
  const followRate = views > 0 ? followers / views : 0;
  const followToReply = followers / Math.max(1, replies);
  const bookmark = followers >= 5 && views >= 100
    ? Math.min(10, Math.round((followRate / 0.015) * 8 + (followToReply >= 2.5 ? 2 : 0)))
    : 0;
  const experience = /我们|我司|亲测|实测|用过|实操|复盘|踩坑|换成|用了|实际/.test(body);
  const dissent = /但是|不过|不推荐|缺点|放弃|改用|踩坑|反而|失败|后来/.test(body);
  const density = Math.min(1, (body.match(/\d+(?:\.\d+)?(?:%|天|个月|次|元|人|单|年|美元)/g) || []).length / 3);
  const age = row.date ? year - Number(row.date.slice(0, 4)) : -1;
  const recent = age >= 0 ? Math.max(0, 1 - age / 6) : 0;
  const activity = Math.min(1, Math.log10(1 + replies + followers) / 2);
  const promo = /加我微信|私聊报价|扫码进群|招商代理/.test(title + body);
  const advertorial = /本文内容原创为.*(?:有限公司|代理|事务所)|(?:有限公司|代理|事务所)[（(]管理员备注/.test(body);
  const score = relevance ? Math.round(50 * relevance + 16 * experience + 10 * recent + 8 * density +
    8 * activity + 8 * dissent + bookmark - 25 * promo - 12 * advertorial) : 0;
  const tags = [];
  if ((followers >= 5 && views >= 100 && followRate >= 0.015) || (followers >= 10 && followToReply >= 2.5)) tags.push('高收藏');
  if (replies <= 15 && (followers >= 15 || (views >= 100 && followRate >= 0.015))) tags.push('低回复遗珠');
  if (dissent) tags.push('观点分歧');
  if (density >= 0.6) tags.push('数据密集');
  if (age >= 0 && age <= 1) tags.push('近期新帖');
  if (experience && tags.length < 4) tags.push('一线实操');
  return { score, hits, dissent, mustAll, mustPass, coreHit, followRate: Math.round(followRate * 10000) / 10000, tags: tags.slice(0, 4) };
}

export function balanced(rows, count) {
  const sorted = [...rows].sort((a, b) => b.score - a.score || String(b.date).localeCompare(String(a.date)));
  const chosen = new Set(sorted.slice(0, 1));
  const low = r => r.replies <= 15;
  const useful = sorted.filter(r => r.hits.length && r.score > 0);
  const reserve = (predicate, cap) => {
    let n = [...chosen].filter(predicate).length;
    for (const r of useful) {
      if (chosen.size >= count || n >= cap) break;
      if (predicate(r) && !chosen.has(r)) { chosen.add(r); n++; }
    }
  };
  reserve(r => r.dissent, count >= 3 ? 1 : 0);
  reserve(low, Math.round(count * .4));
  reserve(r => !low(r), Math.round(count * .6));
  for (const r of sorted) {
    if (chosen.size >= count) break;
    chosen.add(r);
  }
  return sorted.filter(r => chosen.has(r));
}

export function clipEvidence(raw, terms, size = 220) {
  const clean = String(raw || '').replace(/\s+/g, ' ').trim();
  const lower = clean.toLowerCase();
  const hits = terms.map(t => lower.indexOf(t)).filter(i => i >= 0);
  const start = Math.max(0, Math.min(hits.length ? Math.min(...hits) - 55 : 0, clean.length - size));
  return (start ? '…' : '') + clean.slice(start, start + size) + (start + size < clean.length ? '…' : '');
}

export function boundedReport(stats, items, offset = 0, bytes = 7500) {
  const out = { ...stats, offset, available: items.length, next: null, items: [] };
  const length = x => encodeURIComponent(JSON.stringify(x)).replace(/%../g, 'x').length;
  for (let i = offset; i < items.length; i++) {
    out.items.push(items[i]);
    if (length(out) > bytes - 32) {
      out.items.pop();
      if (!out.items.length) throw Error('Single record too large');
      out.next = i;
      break;
    }
  }
  return out;
}

export async function survey(options, get, parseIndex, parseBody) {
  const { queries, terms, pages, limit, depth, top, concurrency, delay, year } = options;
  const must = options.must || [];
  const exactAny = Boolean(options.exactAny);
  const exactPhrases = exactAny ? queries.map(q => q.toLowerCase().replace(/\s+/g, '')).filter(Boolean) : [];
  const since = options.since || '';
  const indexBudgetMs = options.indexBudgetMs ?? 10000;
  const totalBudgetMs = options.totalBudgetMs ?? 21000;
  const coreTerms = [];
  if (!must.length && queries.length >= 2) {
    const qLower = queries.map(q => q.toLowerCase());
    const cand = new Set();
    for (const q of qLower) {
      for (const tok of q.split(/[\s,，]+/).filter(x => x.length >= 2)) cand.add(tok);
      for (const m of q.matchAll(/[a-z][a-z0-9._-]{1,}/g)) cand.add(m[0]);
    }
    const minQ = Math.max(2, Math.ceil(qLower.length * .5));
    for (const tok of cand) {
      if (qLower.filter(q => q.includes(tok)).length >= minQ) coreTerms.push(tok);
    }
  }
  const seen = new Map();
  const skip = new Set(options.skip);
  const stats = { requests: 0, failed: 0, indexed: 0, screened: 0, titleOnly: 0, stopped: null };
  if (since) Object.assign(stats, { since, skippedOld: 0, skippedUnknown: 0 });
  if (exactAny) stats.skippedLoose = 0;
  let lastStart = 0;
  const pace = async () => {
    if (!delay) return;
    const now = Date.now();
    const target = Math.max(now, lastStart + delay);
    lastStart = target;
    const waitMs = target - now;
    if (waitMs > 0) await new Promise(resolve => setTimeout(resolve, waitMs));
  };
  let failures = 0;
  const read = async path => {
    stats.requests++;
    try {
      const response = await get(path);
      if ([401, 403, 429].includes(response.status)) stats.stopped = 'http_' + response.status;
      if (!response.ok || response.redirected) throw Error('Unavailable');
      const html = await response.text();
      if (/验证码验证|访问过于频繁|正在验证您是否是真人|验证您是真人|<title>[^<]*(?:登录|安全验证|请稍候|Just a moment)/i.test(html)) {
        stats.stopped = 'access_check';
        throw Error('Access check');
      }
      failures = 0;
      return html;
    } catch {
      stats.failed++;
      if (++failures >= 3 && !stats.stopped) stats.stopped = 'request_errors';
      return null;
    }
  };
  const active = new Set(queries);
  const started = Date.now();
  const timedOut = () => {
    if (Date.now() - started < totalBudgetMs || stats.stopped) return false;
    stats.stopped = 'time_budget';
    return true;
  };
  const runPool = async (items, fn, stopEarly = () => false) => {
    let idx = 0;
    const out = new Array(items.length);
    const worker = async () => {
      while (!stats.stopped && !timedOut() && !stopEarly()) {
        const i = idx++;
        if (i >= items.length) return;
        if (delay && stats.requests > 0) await pace();
        if (stats.stopped || timedOut() || stopEarly()) return;
        out[i] = await fn(items[i], i);
      }
    };
    await Promise.all(Array.from({ length: Math.min(concurrency, items.length) }, worker));
    return out;
  };
  let stale = 0;
  const start = options.start || 1;
  for (let page = start; page < start + pages && active.size && !stats.stopped; page++) {
    if (seen.size && Date.now() - started >= indexBudgetMs) {
      stats.indexStop = 'reserve_body_time';
      break;
    }
    stats.lastIndexPage = page;
    const before = seen.size;
    const keys = [...active];
    const results = await runPool(
      keys,
      q => read('/esearch/ajax/search_result_v2/?q=' + encodeURIComponent(q) + '&search_type=questions&time_filter=all&page=' + page),
      () => seen.size >= limit,
    );
    for (let j = 0; j < keys.length; j++) {
      const html = results[j];
      if (html == null) {
        (stats.incompleteQueries ??= []).push({ query: keys[j], page, reason: stats.stopped || 'request_failed' });
        active.delete(keys[j]);
        continue;
      }
      const list = parseIndex(html, keys[j]);
      if (!list.length) {
        active.delete(keys[j]);
        if (html.trim() && !/没有(?:找到|相关)|暂无(?:相关|结果)|未找到|无匹配|no results/i.test(html)) {
          stats.failed++;
          (stats.incompleteQueries ??= []).push({ query: keys[j], page, reason: 'parse_error' });
        }
      }
      for (const row of list) {
        if (seen.size >= limit) break;
        if (skip.has(row.id) || options.exclude.some(term => row.title.toLowerCase().includes(term))) continue;
        if (exactAny && !exactPhrases.some(p => row.title.toLowerCase().replace(/\s+/g, '').includes(p))) { stats.skippedLoose++; continue; }
        if (since) {
          const date = String(row.date || '');
          const day = date + (date.length === 4 ? '-01-01' : date.length === 7 ? '-01' : '');
          if (date.length < since.length || !/^\d{4}(?:-\d{2}(?:-\d{2})?)?$/.test(date) ||
              !Number.isFinite(Date.parse(day)) || new Date(day).toISOString().slice(0, 10) !== day) {
            stats.skippedUnknown++;
            continue;
          }
          if (date.slice(0, since.length) < since) { stats.skippedOld++; continue; }
        }
        if (!seen.has(row.id)) seen.set(row.id, { ...row, ...evaluatePost(row, terms, year, must, coreTerms) });
      }
    }
    stale = seen.size === before ? stale + 1 : 0;
    if (seen.size >= limit || stale >= 2) {
      stats.indexStop = seen.size >= limit ? 'candidate_limit' : 'no_new_ids';
      break;
    }
  }
  stats.indexed = seen.size;
  const allRows = [...seen.values()];
  let candidates;
  if (must.length) {
    const full = allRows.filter(r => r.mustPass);
    const partial = allRows.filter(r => !r.mustPass && r.mustAll > 0);
    const picked = full.length >= depth ? balanced(full, depth) : [...balanced(full, full.length), ...balanced(partial, depth - full.length)];
    candidates = picked.length ? picked : balanced(allRows, Math.min(depth, 10));
  } else if (coreTerms.length) {
    const core = allRows.filter(r => r.coreHit);
    const rest = allRows.filter(r => !r.coreHit);
    candidates = core.length >= depth ? balanced(core, depth) : [...balanced(core, core.length), ...balanced(rest, depth - core.length)];
  } else {
    candidates = balanced(allRows, depth);
  }
  const bodies = await runPool(candidates, async row => {
    const body = await read('/question/' + row.id);
    if (body === null) return;
    const parsed = parseBody(body);
    if (parsed.reason === 'login_wall') stats.stopped = 'login_wall';
    return parsed;
  });
  const screened = [];
  for (let j = 0; j < candidates.length; j++) {
    if (bodies[j] === undefined) continue;
    const row = candidates[j];
    const parsed = bodies[j];
    if (!parsed.ok) continue;
    const opBody = parsed.opBody || '';
    if (opBody) stats.screened++;
    else {
      stats.titleOnly++;
      if (!row.replies && (row.followers || 0) < 10) continue;
    }
    screened.push({ ...row, ...evaluatePost({ ...row, opBody }, terms, year, must, coreTerms), excerpt: opBody ? clipEvidence(opBody, terms) : '' });
  }
  stats.unreadBodies = candidates.length - stats.screened;
  const source = screened.length ? screened : candidates;
  let finalPool = source;
  if (must.length) {
    const matched = source.filter(r => r.mustPass);
    stats.mustMatched = matched.length;
    finalPool = matched;
  } else if (coreTerms.length) {
    const matched = source.filter(r => r.coreHit);
    if (matched.length) finalPool = matched;
  }
  const relevant = finalPool.filter(r => r.score > 0);
  if (relevant.length < finalPool.length) stats.nonPositive = finalPool.length - relevant.length;
  const selected = balanced(relevant, top);
  const width = Math.max(32, Math.min(200, Math.floor(1320 / Math.max(1, selected.length))));
  const coverage = '去重候选 ' + stats.indexed + ' 篇 → 预筛正文 ' + stats.screened + ' 篇' + (stats.titleOnly ? '，另有仅标题 ' + stats.titleOnly + ' 篇' : '') + ' → 脚本推荐 ' + selected.length + ' 篇';
  const result = boundedReport({ ...stats, coverage, layer: stats.screened ? 'op' : 'index' },
    selected.map(r => {
      const item = { id: r.id, title: r.title.slice(0, 55), date: r.date, replies: r.replies, score: r.score, dissent: r.dissent };
      if (r.followers) item.followers = r.followers;
      if (r.views) item.views = r.views;
      if (r.followRate) item.followRate = r.followRate;
      if (r.tags?.length) item.tags = r.tags;
      if (r.excerpt) item.excerpt = clipEvidence(r.excerpt, terms, width);
      return item;
    }), 0, 7040);
  if (result.next !== null) {
    const remaining = selected.slice(result.next).map(r => r.id);
    result.remainingIds = remaining;
    result.next = null;
    while (JSON.stringify(result.remainingIds).length > 370) result.remainingIds.pop();
  }
  return result;
}

export function discussion(doc, path, terms, offset) {
  const post = /^\/question\/(\d+)/.exec(path)?.[1];
  if (!post) throw Error('Open a question first');
  const unique = new Set();
  const groups = new Map();
  const counts = { answer: 0, comment: 0, followUp: 0 };
  const answerDates = new Map();
  const vendorRe = /检测|认证|实验室|服务商|会计|税务|律所|知识产权|代理|咨询|欧税通|跨信通|加v|微信|vx:|\b1[3-9]\d{9}\b/i;
  const dateRe = /\d{4}-\d{2}-\d{2}(?:\s+\d{2}:\d{2})?/;
  const parseDay = s => { const m = /\d{4}-\d{2}-\d{2}/.exec(s || ''); return m ? Date.parse(m[0] + 'T00:00:00Z') : NaN; };
  const extractDate = (owner, sel) => {
    const nodes = owner?.querySelectorAll ? [...owner.querySelectorAll(sel)] : [];
    if (!nodes.length && owner?.querySelector) {
      const one = owner.querySelector(sel) || owner.querySelector('time,.aw-text-color-999');
      if (one) nodes.push(one);
    }
    for (const n of nodes) {
      if (n.classList?.contains?.('pull-right') && /回复|举报/.test(n.textContent || '')) continue;
      const m = dateRe.exec((n.textContent || '').replace(/\s+/g, ' ').trim());
      if (m) return m[0].slice(0, 32);
    }
    return '';
  };
  const pickCommentBody = li => {
    const direct = li.querySelector?.('.aw-comment-txt,.aw-comment-content');
    if (direct) return direct;
    const ps = li.querySelectorAll ? [...li.querySelectorAll('p')] : [];
    for (let i = ps.length - 1; i >= 0; i--) {
      const p = ps[i];
      if (!p.querySelector?.('.pull-right') && !p.querySelector?.('.aw-user-name')) return p;
    }
    return li;
  };
  const add = (element, kind, parent, id, host) => {
    if (!element) return;
    const owner = host || element.closest?.('li,div.aw-item');
    const author = (owner?.querySelector?.('.aw-user-name')?.textContent || '').replace(/\s+/g, ' ').trim();
    const sigSel = kind === 'answer' ? '.aw-signature,.aw-user-intro,.mod-head .text-color-999' : '.aw-signature,.aw-user-intro';
    const sig = (owner?.querySelector?.(sigSel)?.textContent || '').replace(/\s+/g, ' ').trim().slice(0, 80);
    const copy = element.cloneNode(true);
    copy.querySelectorAll('script,style,form,button,.aw-comment-box,.aw-user-name,.aw-signature,.aw-comment-actions,.pull-right').forEach(n => n.remove());
    const text = copy.textContent.replace(/\s+/g, ' ').trim();
    if (!text) return;
    const timeSel = kind === 'answer'
      ? '.mod-footer .meta .text-color-999.pull-right,.mod-footer .text-color-999,time,.aw-text-color-999'
      : 'time,.aw-text-color-999,.text-color-999,p.clearfix span,span';
    const time = extractDate(owner, timeSel);
    const key = JSON.stringify([kind, parent, id || [time, author, text]]);
    if (unique.has(key)) return;
    unique.add(key);
    counts[kind]++;
    const dayMs = parseDay(time);
    if (kind === 'answer' && id && Number.isFinite(dayMs)) answerDates.set(id, dayMs);
    const parentMs = kind === 'comment' ? answerDates.get(parent) : NaN;
    const followUp = kind === 'comment' && Number.isFinite(dayMs) && Number.isFinite(parentMs) && dayMs - parentMs >= 30 * 86400000;
    if (followUp) counts.followUp++;
    const ref = { kind, parent: parent.slice(0, 72), id: id?.slice(0, 72), time };
    if (author) ref.author = author;
    if (vendorRe.test(author + ' ' + sig)) ref.maybeVendor = true;
    if (followUp) ref.followUp = true;
    const group = groups.get(text);
    if (group) { group.copies++; if (group.refs.length < 4) group.refs.push(ref); return; }
    const score = evaluatePost({ opBody: text }, terms, 0).score;
    groups.set(text, { score, excerpt: clipEvidence(text, terms), copies: 1, refs: [ref] });
  };
  let unexpandedComments = 0;
  for (const row of doc.querySelectorAll('div.aw-item[id^="answer_list_"]')) {
    const id = row.id.replace('answer_list_', '');
    add(row.querySelector('.markitup-box'), 'answer', post, id, row);
    const btn = row.querySelector('.aw-add-comment');
    const txt = btn?.textContent || '';
    if (btn && (/评论/.test(txt) || btn.classList?.contains?.('aw-add-comment'))) {
      const n = Number(/(\d+)/.exec(txt)?.[1] || 0);
      const box = row.querySelector('.aw-comment-list');
      const loaded = box && box.querySelectorAll ? box.querySelectorAll('li').length : 0;
      if (n > loaded) unexpandedComments += n - loaded;
    }
  }
  for (const li of doc.querySelectorAll('.aw-comment-list li')) {
    const parent = li.closest('[id^="answer_list_"]')?.id.replace('answer_list_', '') || 'question:' + post;
    add(pickCommentBody(li), 'comment', parent, li.id || li.getAttribute('data-id'), li);
  }
  const items = [...groups.values()].sort((a, b) => b.score - a.score);
  const comment = items.findIndex(r => r.refs.some(ref => ref.kind === 'comment'));
  if (comment > 1) items.splice(1, 0, ...items.splice(comment, 1));
  const opDate = extractDate(doc, '.aw-question-detail .meta .text-color-999,.aw-question-detail .meta time,.aw-question-detail .meta .aw-text-color-999');
  const repliesHead = doc.querySelector?.('.aw-mod.aw-question-comment .mod-head h2')?.textContent || '';
  const repliesOnPage = Number(/(\d+)\s*个回复/.exec(repliesHead)?.[1] || 0);
  const meta = { post, answer: counts.answer, comment: counts.comment, scope: 'loaded DOM only' };
  if (opDate) meta.opDate = opDate;
  if (repliesOnPage > 0) meta.repliesOnPage = repliesOnPage;
  if (counts.followUp > 0) meta.followUp = counts.followUp;
  if (unexpandedComments > 0) meta.unexpandedComments = unexpandedComments;
  return boundedReport(meta, items, offset);
}
