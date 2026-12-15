#!/usr/bin/env node
// Offline only. The temporary HOME and synthetic patterns avoid all real user data.
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { performance } from 'node:perf_hooks';
import { fileURLToPath } from 'node:url';

const samples = Number(process.argv[2] ?? 9);
assert(Number.isInteger(samples) && samples >= 1 && samples <= 100, 'Specify 1–100 runs');
const dir = path.dirname(fileURLToPath(import.meta.url));
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'access-bench-'));
try {
  const scripts = path.join(tmp, 'scripts');
  const refs = path.join(tmp, 'references', 'site-patterns');
  fs.mkdirSync(scripts);
  fs.mkdirSync(refs, { recursive: true });
  for (const file of ['match-site.mjs', 'user-data.mjs']) {
    fs.copyFileSync(path.join(dir, file), path.join(scripts, file));
  }
  const domains = ['a.example', 'b.example', 'c.example'];
  for (const name of domains) {
    const body = '---\nbundled: true\n---\n' + name + '\n' + '示例'.repeat(1200);
    fs.writeFileSync(path.join(refs, name + '.md'), body);
  }
  const run = args => execFileSync(process.execPath, [path.join(scripts, 'match-site.mjs'), ...args], {
    cwd: tmp, env: { ...process.env, HOME: tmp, USERPROFILE: tmp }, encoding: 'utf8',
  });
  const separate = () => domains.map(d => run([d])).join('');
  const batch = () => run(domains);
  const normalize = text => text.trim().split('\n\n').sort();
  const expected = normalize(separate());
  assert.equal(expected.length, domains.length);
  assert.deepEqual(normalize(batch()), expected);
  const times = { separate: [], batch: [] };
  for (let i = 0; i < samples; i++) {
    const cases = Object.entries({ separate, batch });
    for (const [key, task] of i % 2 ? cases.reverse() : cases) {
      const start = performance.now();
      const result = task();
      times[key].push(performance.now() - start);
      assert.deepEqual(normalize(result), expected);
    }
  }
  function median(values) {
    values.sort((a, b) => a - b);
    const m = Math.floor(values.length / 2);
    return +((values[m] + values[values.length - 1 - m]) / 2).toFixed(1);
  }
  console.log(JSON.stringify({ samples, domains: domains.length, platform: process.platform,
    node: process.version, separateMedianMs: median(times.separate), batchMedianMs: median(times.batch) }));
} finally {
  fs.rmSync(tmp, { recursive: true, force: true });
}
