import test from 'node:test';
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { formatResearchBatchText, runResearchBatch } from './research-batch.mjs';

const SCRIPT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), 'research-batch.mjs');

test('runResearchBatch fans out V2EX, HN, and static pages concurrently and isolates channel errors', async (t) => {
  let activeChannels = 0,
    maxActiveChannels = 0;
  t.mock.method(globalThis, 'fetch', async (url) => {
    activeChannels++;
    maxActiveChannels = Math.max(maxActiveChannels, activeChannels);
    await new Promise((r) => setTimeout(r, 15));
    activeChannels--;

    if (url.includes('sov2ex.com/api/search')) {
      return Response.json({
        total: 1,
        hits: [{ _source: { id: 501, title: 'Mac Gateway', replies: 4, member: 'op', content: 'test' } }],
      });
    }
    if (url.includes('v2ex.com/api/topics/show.json')) {
      return Response.json([{ id: 501, title: 'Mac Gateway', replies: 4, member: { username: 'op' }, content: 'body' }]);
    }
    if (url.includes('v2ex.com/api/replies/show.json')) {
      return Response.json([{ id: 1, member: { username: 'u1' }, content: 'Surge works great' }]);
    }
    if (url.includes('hn.algolia.com/api/v1/search')) {
      return new Response('upstream error', { status: 502 });
    }
    if (url.startsWith('https://docs.example.org/')) {
      return new Response('<html><head><title>Gateway Guide</title></head><body><main><p>Use VM Gateway.</p></main></body></html>', {
        headers: { 'Content-Type': 'text/html; charset=utf-8' },
      });
    }
    return new Response('not found', { status: 404 });
  });

  const result = await runResearchBatch(
    {
      v2ex: ['mac gateway', 'mac mini gateway'],
      hn: ['mac gateway'],
      urls: ['https://docs.example.org/gateway'],
    },
    { useCache: false, replies: 5, concurrency: 4 },
  );

  assert.ok(maxActiveChannels >= 2, `expected concurrent fan-out, got ${maxActiveChannels}`);
  assert.equal(result.coverage.v2exTopics, 1);
  assert.equal(result.coverage.v2exDeduped, 1);
  assert.equal(result.coverage.pagesReturned, 1);
  assert.equal(result.coverage.channelErrors, 1);
  assert.match(result.errors.hn, /502/);

  const text = formatResearchBatchText(result, 4000);
  assert.match(text, /## V2EX/);
  assert.match(text, /## Hacker News Error/);
  assert.match(text, /## Pages/);
  assert.match(text, /## Coverage/);
});

test('research-batch CLI help and empty input error', () => {
  const help = execFileSync(process.execPath, [SCRIPT, '--help'], { encoding: 'utf8', stdio: 'pipe' });
  assert.match(help, /research-batch\.mjs/);
  assert.throws(
    () => execFileSync(process.execPath, [SCRIPT], { encoding: 'utf8', stdio: 'pipe' }),
    (err) => err.status === 1 && /Expected at least one/.test(err.stderr),
  );
});
