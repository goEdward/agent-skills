// Only fixed stage names and durations go to stderr. Never log inputs or results.
export async function timed(stage, task, ...args) {
  if (process.env.WEB_ACCESS_TIMING !== '1') return task(...args);
  const start = performance.now();
  try {
    return await task(...args);
  } finally {
    const ms = Math.round((performance.now() - start) * 10) / 10;
    process.stderr.write(JSON.stringify({ stage, ms }) + '\n');
  }
}
