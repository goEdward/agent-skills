import { createHash } from 'node:crypto';

// Exact comparison covers the entire extracted document, never the preview.
// Sample deterministic rolling hashes of 12-character shingles for review only.
export function fingerprint(lines) {
  const body = lines.join('\n');
  const digest = createHash('sha256').update(body).digest('hex');
  const sample = new Set();
  let hash = 0,
    power = 1;
  for (let i = 0; i < 12; i++) power = Math.imul(power, 31);
  for (let i = 0; i < body.length; i++) {
    hash = (Math.imul(hash, 31) + body.charCodeAt(i)) | 0;
    if (i >= 12) hash = (hash - Math.imul(body.charCodeAt(i - 12), power)) | 0;
    if (i >= 11 && (hash & 7) === 0 && sample.size < 1024) sample.add(hash);
  }
  return { digest, sample };
}
export function similar(a, b) {
  if (Math.min(a.size, b.size) < 24) return false;
  let common = 0;
  for (const k of a) if (b.has(k)) common++;
  return common / (a.size + b.size - common) >= 0.85;
}
