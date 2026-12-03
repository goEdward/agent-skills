# Script Runtime & Format Reference

Detailed runtime conventions for `scripts/run_listing_pipeline.py` and maintenance checks.

## Output Formats

- `--format listing-markdown` (production default):
  - On failure: returns grouped repair issues and blocking clarification reasons, without repeating successful confirmation rows or emitting final copy.
  - On success: returns the deterministic conclusion, bilingual confirmation block, compact audit, selected source-language fields, and complete Chinese translations.
  - In `full_listing`: groups all source Bullets before their translations and always includes the translated Description.
  - In `title_highlights`: emits only the selected Title and Item Highlights pair.
- `--format markdown`: retains the complete compact audit; a user-requested detailed/full audit still follows `references/full_audit.md` and must be assembled by the model from the validated result.
- JSON output is for script diagnosis only.
- The pre-draft `scripts/kwfreq.py` calculation is the only separate component call during normal generation and never replaces final validation.
- If no Python 3 launcher is available, apply the native-copy gate and return only a clearly labeled unverified draft.

## Payload, Encoding, and Temporary Files

- The pipeline accepts UTF-8 JSON with or without a BOM through `--file`, and JSON on stdin where shell redirection is available.
- Boolean flags must be unquoted JSON booleans, `min_count` values must be finite non-negative JSON integers, and documented collection fields must remain lists.
- Keep temporary payloads in the operating system's temporary directory and reuse source records across repairs; clean them up when the generation attempt ends, including on failure.
- On Windows, keep `-X utf8` so Chinese output is safe under legacy code pages.
- The scripts use only the Python standard library. Treat `FAIL` as blocking and review every `WARN` without adding filler.

## Maintenance Self-Test

After changing the skill or its scripts, run:

- macOS/Linux: `<python-launcher> "<SKILL_DIR>/scripts/selftest.py"`
- Windows PowerShell: `<python-launcher> -X utf8 "<SKILL_DIR>\scripts\selftest.py"`

Follow with Python compilation (`py_compile`) before using the skill for production output.
