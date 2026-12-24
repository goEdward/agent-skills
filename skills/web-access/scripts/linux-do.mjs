#!/usr/bin/env node
// Generate Browser MCP commands only. Network access stays in the owned tab.
import { realpathSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

export function clean(html) {
  const root = document.createElement('template');
  root.innerHTML = html;
  const fence = String.fromCharCode(96).repeat(3);
  const blocks = [];
  function render(n) {
    if (n.nodeType === 3) return n.data.replace(/\s+/g, ' ');
    const k = n.localName;
    if (['script','style','button','svg','noscript','iframe','object','template'].includes(k)
      || n.matches?.('.meta,.quote-controls,.avatar,.badge-notification,.lightbox-wrapper .filename')) return '';
    if (k === 'img') return n.classList.contains('emoji') ? n.alt : '[图片未读取 ' + (n.alt || '') + ']';
    if (k === 'br') return '\n';
    if (k === 'pre') {
      blocks.push(n.textContent);
      return '\n' + fence + '\n' + String.fromCharCode(0) + '\n' + fence + '\n';
    }
    const x = Array.from(n.childNodes, render).join('');
    if (k === 'code') return String.fromCharCode(96) + x + String.fromCharCode(96);
    if (k === 'li') return '\n- ' + x.trim() + '\n';
    if (k === 'blockquote') return '\n> ' + x.trim().split('\n').join('\n> ') + '\n';
    if (k === 'aside' && n.dataset.post) return '\n引用#' + n.dataset.post + ' ' + x + '\n';
    if (k === 'th' || k === 'td') return x + ' | ';
    if (/^(p|div|section|aside|ol|ul|tr|details|summary|h[1-6])$/.test(k)) return '\n' + x.trim() + '\n';
    return x;
  }
  let i = 0;
  return render(root.content).replace(/\n[ \t\n]+/g, '\n').trim().replace(/\x00/g, () => blocks[i++]);
}

export function chunk(rows, limit = 6800) {
  const encoder = new TextEncoder();
  const bytes = s => encoder.encode(s).length;
  const parts = [];
  let part = '';
  function flush() {
    if (part) parts.push(part);
    part = '';
  }
  for (const [header, body] of rows) {
    if (bytes(part + header + body) + 1 > limit) flush();
    let label = header;
    const room = limit - bytes(header + '续 ') - 1;
    if (room < 4) throw Error('header too long');
    let rest = body;
    if (bytes(rest) > room) {
      let buf = '', used = 0;
      for (const c of rest) {
        const len = bytes(c);
        if (used + len > room) {
          const split = buf.lastIndexOf('\n');
          const end = split < buf.length / 2 || bytes(buf.slice(split+1)) + len > room ? buf.length : split + 1;
          parts.push(label + buf.slice(0, end));
          label = header + '续 ';
          buf = buf.slice(end);
          used = bytes(buf);
        }
        buf += c;
        used += len;
      }
      rest = buf;
    }
    part += label + rest + '\n';
  }
  flush();
  return parts;
}

function getParts(args) {
  if (location.origin !== 'https://linux.do') throw Error('wrong origin');
  const parts = window.__webAccessLinuxDoParts;
  if (!parts || args.some(i => typeof parts[i] !== 'string')) throw Error('missing part');
  return JSON.stringify(args.map(i => [i, parts[i]]));
}

async function run(mode, args, clean, chunk) {
  const start = performance.now();
  const elapsed = () => Math.round(performance.now() - start);
  if (location.origin !== 'https://linux.do') throw Error('wrong origin');
  const key = '__webAccessLinuxDoParts';
  delete window[key];
  let calls = 0;
  async function get(path) {
    calls++;
    const r = await fetch(path, { mode: 'same-origin', redirect: 'error', cache: 'no-store' });
    if (!r.ok) throw Error('HTTP ' + r.status);
    if (!r.headers.get('content-type')?.includes('json')) throw Error('expected JSON, check verification');
    const data = await r.json();
    if (data.errors?.length || data.error_type) throw Error('site error');
    return data;
  }
  async function batch(items, fn) {
    for (let i = 0; i < items.length; i += 3) {
      await Promise.all(items.slice(i, i + 3).map(fn));
    }
  }
  const session = await get('/session/current.json');
  if (!(session.current_user?.id > 0)) return JSON.stringify({ login: false });
  const loginMs = elapsed();
  if (mode === 'search') {
    const results = await Promise.all(args.map(q => get('/search.json?q=' + encodeURIComponent(q))));
    const found = new Map();
    const counts = results.map((d, i) => {
      if (!d.topics && !Array.isArray(d.posts)) throw Error('unknown search response');
      const topics = d.topics ?? [];
      const snippets = new Map();
      for (const p of d.posts ?? []) {
        if (p.blurb && (!snippets.has(p.topic_id) || p.post_number === 1)) snippets.set(p.topic_id, p);
      }
      topics.forEach((t, j) => {
        if (!found.has(t.id)) found.set(t.id, { id:t.id, title:t.title, date:t.created_at?.slice(0,10), count:t.posts_count, ranks:[] });
        const item = found.get(t.id);
        item.ranks.push([i+1, j+1]);
        const post = snippets.get(t.id);
        if (post && (!item.hit || (post.post_number === 1 && item.hitFloor !== 1))) {
          item.hit = clean(post.blurb).slice(0, 110);
          if (Number.isSafeInteger(post.post_number) && post.post_number > 0) item.hitFloor = post.post_number;
        }
      });
      return topics.length;
    });
    return JSON.stringify({counts, candidates:[...found.values()], calls, loginMs, ms:elapsed()});
  }
  const topics = [];
  await batch(args, async id => {
    const d = await get('/t/' + id + '.json');
    if (d.id !== id || !Array.isArray(d.post_stream?.stream)) throw Error('topic mismatch');
    const ids = new Set(d.post_stream.stream);
    if (!ids.size || [...ids].some(x => !Number.isSafeInteger(x) || x < 1)) throw Error('invalid stream');
    const posts = new Map();
    const add = rows => {
      for (const p of rows) {
        if (ids.has(p.id) && (p.topic_id == null || p.topic_id === id) && typeof p.cooked === 'string') posts.set(p.id,p);
      }
    };
    add(d.post_stream.posts);
    topics.push({id, title:d.title, ids, posts, add, initial:posts.size});
  });
  const firstMs = elapsed() - loginMs;
  for (let pass = 0; pass < 2; pass++) {
    const jobs = [];
    for (const t of topics) {
      const missing = [...t.ids].filter(id => !t.posts.has(id));
      for (let i=0; i<missing.length; i+=20) jobs.push([t, missing.slice(i, i+20)]);
    }
    if (!jobs.length) break;
    await batch(jobs, async ([t, ids]) => {
      const path = '/t/' + t.id + '/posts.json?' + ids.map(id => 'post_ids[]=' + id).join('&');
      const d = await get(path);
      t.add(d.post_stream?.posts ?? d.posts ?? []);
    });
  }
  const extraMs = elapsed() - loginMs - firstMs;
  const rows = [], summary = [];
  for (const t of topics.sort((a,b) => args.indexOf(a.id) - args.indexOf(b.id))) {
    const posts = [...t.posts.values()].sort((a,b) => a.post_number - b.post_number);
    const main = posts.find(p => p.post_number === 1);
    const authors = new Map();
    if (main?.username) authors.set(main.username, '楼主');
    const missing = [...t.ids].filter(id => !t.posts.has(id)).length;
    summary.push({id:t.id, title:t.title, initial:t.initial, total:t.ids.size, missing, complete:!!main && !missing});
    for (const p of posts) {
      if (!authors.has(p.username)) authors.set(p.username, 'u' + (authors.size + 1));
      const reply = p.reply_to_post_number ? ' →' + p.reply_to_post_number : '';
      const header = t.id + '#' + p.post_number + ' ' + authors.get(p.username) + ' ' + p.created_at.slice(0,16) + 'Z' + reply + ' ';
      rows.push([header, clean(p.cooked) || '[无可读文字]']);
    }
  }
  const parts = chunk(rows);
  if (parts.length > 1) window[key] = parts;
  return JSON.stringify({summary, calls, loginMs, firstMs, extraMs, ms:elapsed(), parts:parts.length, first:parts[0]});
}

export function command(tab, mode, ...args) {
  const positive = s => /^[1-9][0-9]*$/.test(s) && Number.isSafeInteger(Number(s));
  if (!positive(tab) || !['search','read','part'].includes(mode) || !args.length) throw Error('expected tab ID, mode and arguments');
  if (mode === 'search') {
    args = [...new Set(args.map(x => x.trim()))];
    if (args.length > 3 || args.some(x => !x)) throw Error('expected 1-3 queries');
  } else {
    if (!args.every(positive)) throw Error('expected positive IDs or part indices');
    args = [...new Set(args.map(Number))];
  }
  if (mode === 'part') {
    const js = '(' + getParts + ')(' + JSON.stringify(args) + ')';
    return 'tab select ' + tab + '\neval "' + js.replace(/\r?\n\s*/g,' ') + '" --max all';
  }
  const data = encodeURIComponent(JSON.stringify(args)).replace(/'/g,'%27');
  const js = `(${run})('${mode}',JSON.parse(decodeURIComponent('${data}')),${clean},${chunk})`;
  const line = js.replace(/\r?\n\s*/g,' ');
  if (line.includes('"')) throw Error('unsafe MCP quoting');
  return 'tab select ' + tab + '\neval "' + line + '" --max all';
}

if (process.argv[1] && realpathSync(process.argv[1]) === fileURLToPath(import.meta.url)) {
  process.stdout.write(command(...process.argv.slice(2)));
}
