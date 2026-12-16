// Pure functions below are shared by Node and the generated same-origin page function.
// Keep them self-contained, with explicit semicolons for the single-line browser transport.
export function evaluatePost(row, terms, year, must = []) {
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
  }
  const experience = /我们|我司|亲测|实测|用过|实操|复盘|踩坑|换成|用了|实际/.test(body);
  const dissent = /但是|不过|不推荐|缺点|放弃|改用|踩坑|反而|失败|后来/.test(body);
  const density = Math.min(1, (body.match(/\d+(?:\.\d+)?(?:%|天|个月|次|元|人|单|年|美元)/g) || []).length / 3);
  const age = row.date ? year - Number(row.date.slice(0, 4)) : -1;
  const recent = age >= 0 ? Math.max(0, 1 - age / 6) : 0;
  const activity = Math.min(1, Math.log10(1 + Number(row.replies || 0) + Number(row.followers || 0)) / 2);
  const promo = /加我微信|私聊报价|扫码进群|招商代理/.test(title + body);
  const score = relevance ? Math.round(50 * relevance + 16 * experience + 10 * recent + 8 * density +
    8 * activity + 8 * dissent - 25 * promo) : 0;
  return { score, hits, dissent, mustAll, mustPass };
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
  const seen = new Map();
  const skip = new Set(options.skip);
  const stats = { requests: 0, failed: 0, indexed: 0, screened: 0, stopped: null };
  const wait = () => new Promise(resolve => setTimeout(resolve, delay));
  let failures = 0;
  const read = async path => {
    stats.requests++;
    try {
      const response = await get(path);
      if ([401, 403, 429].includes(response.status)) stats.stopped = 'http_' + response.status;
      if (!response.ok || response.redirected) throw Error('Unavailable');
      const html = await response.text();
      if (/验证码验证|访问过于频繁|<title>[^<]*(?:登录|安全验证|Just a moment)/i.test(html)) {
        stats.stopped = 'access_check';
        throw Error('Access check');
      }
      failures = 0;
      return html;
    } catch {
      stats.failed++;
      if (++failures >= 3 && !stats.stopped) stats.stopped = 'request_errors';
      return '';
    }
  };
  const active = new Set(queries);
  const started = Date.now();
  const timedOut = () => {
    if (Date.now() - started < 21000 || stats.stopped) return false;
    stats.stopped = 'time_budget';
    return true;
  };
  let stale = 0;
  const start = options.start || 1;
  for (let page = start; page < start + pages && active.size && !stats.stopped; page++) {
    if (seen.size && Date.now() - started >= 10000) {
      stats.indexStop = 'reserve_body_time';
      break;
    }
    stats.lastIndexPage = page;
    const before = seen.size;
    const keys = [...active];
    for (let i = 0; i < keys.length && !stats.stopped && seen.size < limit; i += concurrency) {
      if (timedOut()) break;
      if (stats.requests) await wait();
      const group = keys.slice(i, i + concurrency);
      const results = await Promise.all(group.map(q => read('/esearch/ajax/search_result_v2/?q=' +
        encodeURIComponent(q) + '&search_type=questions&time_filter=all&page=' + page)));
      for (const [j, html] of results.entries()) {
        const list = parseIndex(html, group[j]);
        if (!list.length) active.delete(group[j]);
        for (const row of list) {
          if (seen.size >= limit) break;
          if (skip.has(row.id) || options.exclude.some(term => row.title.toLowerCase().includes(term))) continue;
          if (!seen.has(row.id)) seen.set(row.id, { ...row, ...evaluatePost(row, terms, year, must) });
        }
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
  } else {
    candidates = balanced(allRows, depth);
  }
  const screened = [];
  for (let i = 0; i < candidates.length && !stats.stopped; i += concurrency) {
    if (timedOut()) break;
    await wait();
    const batch = candidates.slice(i, i + concurrency);
    const bodies = await Promise.all(batch.map(row => read('/question/' + row.id)));
    for (const [j, row] of batch.entries()) {
      const parsed = parseBody(bodies[j]);
      if (parsed.reason === 'login_wall') stats.stopped = 'login_wall';
      if (!parsed.opBody) continue;
      stats.screened++;
      const opBody = parsed.opBody;
      screened.push({ ...row, ...evaluatePost({ ...row, opBody }, terms, year, must), excerpt: clipEvidence(opBody, terms) });
    }
  }
  stats.unreadBodies = candidates.length - screened.length;
  const source = screened.length ? screened : candidates;
  let finalPool = source;
  if (must.length) {
    const matched = source.filter(r => r.mustPass);
    stats.mustMatched = matched.length;
    finalPool = matched;
  }
  const selected = balanced(finalPool, top);
  const width = Math.max(32, Math.min(220, Math.floor(1550 / Math.max(1, selected.length))));
  const coverage = '去重候选 ' + stats.indexed + ' 篇 → 预筛正文 ' + stats.screened + ' 篇 → 脚本推荐 ' + selected.length + ' 篇';
  const result = boundedReport({ ...stats, coverage, layer: screened.length ? 'op' : 'index' },
    selected.map(r => ({ id: r.id, title: r.title.slice(0, 55), date: r.date, replies: r.replies,
      score: r.score, dissent: r.dissent, excerpt: r.excerpt ? clipEvidence(r.excerpt, terms, width) : undefined })), 0, 7040);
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
  const counts = { answer: 0, comment: 0 };
  const add = (element, kind, parent, id) => {
    if (!element) return;
    const copy = element.cloneNode(true);
    copy.querySelectorAll('script,style,form,button,.aw-comment-box,.aw-user-name,.aw-signature,.aw-comment-actions').forEach(n => n.remove());
    const text = copy.textContent.replace(/\s+/g, ' ').trim();
    if (!text) return;
    const time = (element.closest('li,div.aw-item')?.querySelector('time,.aw-text-color-999')?.textContent || '').trim().slice(0, 32);
    const key = JSON.stringify([kind, parent, id || [time, text]]);
    if (unique.has(key)) return;
    unique.add(key);
    counts[kind]++;
    const ref = { kind, parent: parent.slice(0, 72), id: id?.slice(0, 72), time };
    const group = groups.get(text);
    if (group) { group.copies++; if (group.refs.length < 4) group.refs.push(ref); return; }
    const score = evaluatePost({ opBody: text }, terms, 0).score;
    groups.set(text, { score, excerpt: clipEvidence(text, terms), copies: 1, refs: [ref] });
  };
  for (const row of doc.querySelectorAll('div.aw-item[id^="answer_list_"]')) {
    const id = row.id.replace('answer_list_', '');
    add(row.querySelector('.markitup-box'), 'answer', post, id);
  }
  for (const li of doc.querySelectorAll('.aw-comment-list li')) {
    const parent = li.closest('[id^="answer_list_"]')?.id.replace('answer_list_', '') || 'question:' + post;
    add(li.querySelector('.aw-comment-txt,.aw-comment-content') || li, 'comment', parent, li.id || li.getAttribute('data-id'));
  }
  const items = [...groups.values()].sort((a, b) => b.score - a.score);
  const comment = items.findIndex(r => r.refs.some(ref => ref.kind === 'comment'));
  if (comment > 1) items.splice(1, 0, ...items.splice(comment, 1));
  return boundedReport({ post, ...counts, scope: 'loaded DOM only' }, items, offset);
}
