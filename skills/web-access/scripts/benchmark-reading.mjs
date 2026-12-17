// Reproducible offline comparison of reading a whole page and selecting evidence.
import { readFileSync } from 'node:fs';
import { performance } from 'node:perf_hooks';
import assert from 'node:assert/strict';
import { extractDocument } from './lib/extract.mjs';
import { selectPage } from './lib/select.mjs';
const sample = readFileSync(new URL('./fixtures/reading.html', import.meta.url), 'utf8');
const page = sample.replace(
  '<main>',
  '<main>' +
    Array.from(
      { length: 100 },
      (_, i) => '<h2>章节' + i + '</h2><p>' + '正文内容用于模拟长文。'.repeat(50) + '</p>',
    ).join(''),
);
const times = [];
let doc;
for (let i = 0; i < 11; i++) {
  const start = performance.now();
  doc = extractDocument(page, 'text/html', 'https://example.org');
  times.push(performance.now() - start);
}
const full = selectPage(doc, { maxChars: 1000000 });
const preview = selectPage(doc);
const tables = selectPage(doc, { tables: true });
const outline = selectPage(doc, { outline: true });
const checks = ['| 99 | 99 |', '    print(x)', '[来源](https://example.org/ref)'];
assert.ok(checks.every((c) => full.text.includes(c)));
assert.ok(!preview.text.includes(checks[0]) && tables.text.includes(checks[0]));
console.log(
  JSON.stringify({
    medianMs: times.sort((a, b) => a - b)[5],
    htmlChars: page.length,
    fullChars: full.text.length,
    outlineChars: outline.text.length,
    tableChars: tables.text.length,
    checks: checks.length,
  }),
);
