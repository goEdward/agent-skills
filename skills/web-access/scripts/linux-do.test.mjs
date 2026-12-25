import test from 'node:test';
import assert from 'node:assert/strict';
import vm from 'node:vm';
import { clean, command, chunk } from './linux-do.mjs';

function fixture(handler, origin = 'https://linux.do') {
  const calls = [];
  let pending = 0, peak = 0;
  const context = vm.createContext({
    location: { origin }, window: {}, performance, TextEncoder,
    document: { createElement(type) {
      assert.equal(type, 'template');
      return { set innerHTML(value) { this.content = { nodeType: 3, data: value }; } };
    }},
    async fetch(path, options) {
      assert.equal(options.mode, 'same-origin');
      assert.equal(options.redirect, 'error');
      calls.push(path);
      peak = Math.max(peak, ++pending);
      const data = await handler(path);
      pending--;
      return typeof data === 'number' ? new Response('', {status:data}) : Response.json(data);
    }
  });
  async function run(...args) {
    const cmd = command('42', ...args);
    const match = cmd.match(/^tab select 42\neval "([^"\n]+)" --max all$/);
    assert.ok(match);
    return JSON.parse(await vm.runInContext(match[1], context));
  }
  return {calls,run,peak:()=>peak};
}

function htmlFixture(html) {
  const document = {
    createElement() {
      const fragment = { nodeType: 11, childNodes: [] };
      const stack = [fragment];
      const token = /<!--[\s\S]*?-->|<(\/)?([a-z][a-z0-9-]*)\b([^>]*)>|[^<]+/gi;
      let match;
      while ((match = token.exec(html))) {
        if (match[0].startsWith('<!--')) continue;
        if (match[2]) {
          const closing = !!match[1], name = match[2].toLowerCase();
          if (closing) {
            for (let i = stack.length - 1; i > 0; i--) {
              if (stack[i].localName === name) { stack.length = i; break; }
            }
            continue;
          }
          const attrs = Object.fromEntries([...match[3].matchAll(/([\w-]+)(?:="([^"]*)")?/g)].map(x => [x[1], x[2] || '']));
          const node = {
            nodeType: 1, localName: name, childNodes: [], dataset: {},
            classList: { contains: value => (attrs.class || '').split(/\s+/).includes(value) },
            matches: selector => selector === '.meta' && (attrs.class || '').split(/\s+/).includes('meta'),
            get textContent() { return this.childNodes.map(child => child.textContent).join(''); },
            alt: attrs.alt || ''
          };
          if (attrs['data-post']) node.dataset.post = attrs['data-post'];
          stack.at(-1).childNodes.push(node);
          if (!['img','br','hr','input','meta','link'].includes(name)) stack.push(node);
        } else {
          stack.at(-1).childNodes.push({nodeType:3, data:match[0], textContent:match[0]});
        }
      }
      return {content:fragment, set innerHTML(value) { void value; }};
    }
  };
  return document;
}
const session = {current_user:{id:1}};
const post = id => ({id, post_number:id, username:'tester', created_at:'2025-02-01T13:45:00Z', cooked:'Return Client name'});
const topic = n => ({id:7,title:'Example',post_stream:{stream:Array.from({length:n},(_,i)=>i+1), posts:[post(1)]}});

test('reject unsafe inputs, wrong origin and anonymous requests', async () => {
  assert.throws(()=>command('1\nreload','read','7'));
  assert.throws(()=>command('1','read','1&x=2'));
  assert.throws(()=>command('1','search','a','b','c','d'));
  const wrong = fixture(()=>session,'https://example.org');
  await assert.rejects(wrong.run('read','7'),/origin/);
  assert.equal(wrong.calls.length,0);
  const anon = fixture(()=>({}));
  assert.deepEqual(await anon.run('search','a'),{login:false});
  assert.deepEqual(anon.calls,['/session/current.json']);
});

test('empty results, safe query round trip and shared candidate ranks', async () => {
  const query = 'x "it\'s"\\n \n示例';
  const f = fixture(path=>path.startsWith('/session')?session:path.endsWith('empty')?{posts:[]}:
    {topics:[{id:7,title:'sample'}],posts:[{topic_id:7,blurb:'Return Client name'}]});
  const r = await f.run('search','empty',query,'control');
  assert.equal(new URL(f.calls[2],'https://linux.do').searchParams.get('q'),query);
  assert.deepEqual(r.counts,[0,1,1]);
  assert.equal(r.candidates.length,1);
  assert.deepEqual(r.candidates[0].ranks,[[2,1],[3,1]]);
  assert.equal(r.candidates[0].hit,'Return Client name');
});

test('batch only missing IDs, reject duplicates and unexpected IDs, retry gaps once', async () => {
  const seen = [];
  const f=fixture(path=>{
    if (path.startsWith('/session')) return session;
    if (path==='/t/7.json') return topic(84);
    const ids=new URL(path,'https://linux.do').searchParams.getAll('post_ids[]').map(Number);
    const retry=seen.includes(2);
    seen.push(...ids);
    return {posts:[post(1),post(1000),...ids.filter(x=>x!==3 && (x!==2 || retry)).map(post)]};
  });
  const data=await f.run('read','7','7');
  assert.equal(data.summary[0].missing,1);
  assert.equal(data.summary[0].complete,false);
  assert.deepEqual(seen.slice(-2),[2,3]);
  assert.equal(new Set(seen).size,83);
  assert.equal(seen.length,85);
  assert.equal(f.peak(),3);
});

test('stop dispatch on 403, 429 and unexpected content', async () => {
  for(const code of [403,429,200]){
    const f=fixture(path=>path.startsWith('/session')?session:path==='/t/7.json'?topic(201):code);
    const data = await f.run('read','7');
    assert.equal(data.stopped,true);
    assert.match(data.errors[0].error,/HTTP|JSON/);
    assert.equal(data.summary[0].missing,200);
    assert.equal(data.summary[0].complete,false);
    assert.match(data.first,/7#1 /);
    assert.equal(f.calls.length,5);
  }
});

test('UTF-8 split, no lost text, follow-up parts use no requests', async () => {
  const body = '配置🙂abcdef\n'.repeat(1600);
  const parts = chunk([['H ',body]],100);
  assert.ok(parts.every(p=>Buffer.byteLength(p)<=100));
  assert.equal(parts.map(p=>p.replace(/^H (续 )?/,'')).join(''),body+'\n');
  const f=fixture(path=>{
    if(path.startsWith('/session'))return session;
    const d=topic(1);
    d.post_stream.posts[0].cooked=body;
    return d;
  });
  const data=await f.run('read','7');
  assert.equal(data.summary[0].complete,true);
  const next=await f.run('part',...Array.from({length:data.parts-1},(_,i)=>String(i+1)));
  assert.ok(next.length>1);
  assert.equal(f.calls.length,2);
});

test('readable cleaning retains paragraphs, lists, quotes, code and image markers', async () => {
  const html = '<p>Intro</p><blockquote data-post="8"><p>Quoted</p></blockquote>' +
    '<ul><li>One</li><li>Two</li></ul><pre>first line\n  second line</pre>' +
    '<p>See <code>quota_disable_threshold</code><br>after</p><img alt="diagram">';
  const context = vm.createContext({document:htmlFixture(html),TextEncoder});
  const output = vm.runInContext('(' + clean.toString() + ')(' + JSON.stringify(html) + ')', context);
  assert.match(output,/Intro\n/);
  assert.match(output,/> Quoted/);
  assert.match(output,/- One/);
  assert.match(output,/- Two/);
  assert.match(output,/first line\n  second line/);
  assert.match(output,/\x60quota_disable_threshold\x60\nafter/);
  assert.match(output,/\[图片未读取 diagram\]/);
});

test('search favors a main-post hit across queries, preserving reply and unknown floors', async () => {
  const f = fixture(path => {
    if (path.startsWith('/session')) return session;
    const main = path.endsWith('second');
    return {
      topics: [{id:7}, {id:8}, {id:9}],
      posts: [
        {topic_id:7, post_number:3, blurb:'aside'},
        {topic_id:8, post_number:5, blurb:'reply'},
        {topic_id:9, blurb:'unknown'},
        ...(main ? [{topic_id:7, post_number:1, blurb:'main'}] : []),
      ],
    };
  });
  const result = await f.run('search', 'first', 'second');
  assert.deepEqual(result.candidates.map(c => [c.hit,c.hitFloor]),
    [['main',1],['reply',5],['unknown',undefined]]);
  assert.deepEqual(result.candidates[0].ranks, [[1,1],[2,1]]);
  assert.equal(f.calls.length, 3);
});

test('partial search, topic and reply failures retain successful rows without retrying failed calls', async () => {
  const f = fixture(path => {
    if (path.startsWith('/session')) return session;
    if (path.endsWith('good')) return {topics:[{id:7,title:'example'}]};
    if (path.endsWith('none')) return {topics:[]};
    if (path === '/t/7.json') return topic(23);
    if (path.includes('post_ids[]=22')) return {posts:[post(22),post(23)]};
    return 504;
  });
  const search = await f.run('search','bad','good','none');
  assert.deepEqual(search.counts,[null,1,0]);
  assert.deepEqual(search.candidates[0].ranks,[[2,1]]);
  assert.deepEqual(search.errors,[{queryIndex:1,error:'HTTP 504'}]);
  const read = await f.run('read','7','8');
  assert.equal(read.stopped,false);
  assert.deepEqual(read.errors.map(e=>e.topic),[8,7]);
  assert.equal(read.calls,5);
  assert.equal(read.summary[0].missing,20);
  assert.match(read.first,/7#23 /);
});

test('access restriction preserves other responses in flight but cancels new topics and gap fills', async () => {
  const f = fixture(path=>path.startsWith('/session') ? session : path==='/t/7.json' ? topic(44) : 403);
  const r = await f.run('read','7','8','9','10');
  assert.equal(r.stopped,true);
  assert.equal(f.calls.length,4);
  assert.deepEqual(r.errors.at(-1),{error:'skipped',count:1});
  assert.equal(r.summary[0].missing,43);
});

test('spread sample fetches only requested stream positions and never claims full coverage', async () => {
  const f = fixture(path => {
    if (path.startsWith('/session')) return session;
    if (path==='/t/7.json') return topic(101);
    const ids = new URL(path,'https://linux.do').searchParams.getAll('post_ids[]').map(Number);
    return {posts:ids.map(post)};
  });
  const r = await f.run('read','--sample','3','7');
  assert.equal(r.calls,3);
  assert.deepEqual(r.first.match(/7#\d+/g),['7#1','7#2','7#52','7#101']);
  const s = r.summary[0];
  assert.deepEqual([s.complete,s.selected,s.total,s.missing,s.returnedReplies],[false,4,101,0,3]);
  assert.throws(()=>command('42','read','--sample','0','7'));
  assert.throws(()=>command('42','read','--sample','2','--since','2026-01-01','7'),/cannot combine/);
});

test('local calendar filters replies while retaining the original topic', async () => {
  const f=fixture(path=>{
    if (path.startsWith('/session')) return session;
    const d = topic(4);
    d.post_stream.posts.push({...post(2),created_at:'2026-12-15T18:42:00Z'},
      {...post(3),created_at:'2026-12-16T17:00:00Z'},{...post(4),created_at:null});
    return d;
  });
  const r = await f.run('read','--timezone','Asia/Shanghai','--since','2026-12-16','--until','2026-12-16','7');
  assert.deepEqual(r.first.match(/7#\d+/g),['7#1','7#2']);
  const s = r.summary[0];
  assert.deepEqual([s.complete,s.returnedReplies,s.outsideWindow,s.unknownDates],[false,1,1,1]);
});
