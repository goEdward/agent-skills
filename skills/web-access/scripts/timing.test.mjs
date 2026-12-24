import test from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { timed } from './lib/timing.mjs';

test('timing is opt-in and leaves CLI stdout and failure exit codes unchanged', () => {
  const run = (enabled, ...args) => spawnSync(process.execPath, ['fetch-clean.mjs', ...args], {
    cwd: new URL('.', import.meta.url), encoding: 'utf8',
    env: { ...process.env, WEB_ACCESS_TIMING: enabled },
  });
  const args = ['file', 'fixtures/reading.html', '--json'];
  const normal = run('0', ...args);
  const measured = run('1', ...args);
  assert.equal(normal.status, 0);
  assert.equal(normal.stderr, '');
  assert.equal(measured.status, 0);
  assert.deepEqual(JSON.parse(measured.stdout), JSON.parse(normal.stdout));
  const timing = JSON.parse(measured.stderr);
  assert.deepEqual(Object.keys(timing), ['stage', 'ms']);
  assert.equal(timing.stage, 'fetch-clean.total');
  assert.ok(Number.isFinite(timing.ms) && timing.ms >= 0);
  const failed = run('1', ...args, '--mode', 'invalid');
  assert.equal(failed.status, 1);
  assert.equal(JSON.parse(failed.stderr.trim().split('\n').at(-1)).stage, 'fetch-clean.total');
});

test('timed stages report failed work without recording private inputs', async t => {
  const old = process.env.WEB_ACCESS_TIMING;
  t.after(() => {
    if (old === undefined) delete process.env.WEB_ACCESS_TIMING;
    else process.env.WEB_ACCESS_TIMING = old;
  });
  process.env.WEB_ACCESS_TIMING = '1';
  const rows = [];
  t.mock.method(process.stderr, 'write', chunk => { rows.push(JSON.parse(chunk)); return true; });
  await assert.rejects(timed('v2ex.search', async q => { throw Error(q); }, 'private query'), /private query/);
  assert.equal(await timed('v2ex.read', async () => 'private text'), 'private text');
  assert.deepEqual(rows.map(r => r.stage), ['v2ex.search', 'v2ex.read']);
  assert.doesNotMatch(JSON.stringify(rows), /private/);
});
