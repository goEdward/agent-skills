# Script Runtime & Format Reference

Detailed runtime conventions for `scripts/run_listing_pipeline.py` and maintenance checks.

## Resolve Python once

Use the client-provided Python when available. Otherwise run the probe from the actual skill directory. It checks the interpreter version and prints an absolute executable. Keep the executable and options separate. If local script execution is restricted, use the same candidates directly without changing the execution policy.

PowerShell (replace both placeholders):

```powershell
$pythonExe = & "<SKILL_DIR>/scripts/find-python.ps1"
& $pythonExe -B -X utf8 "<SKILL_DIR>/scripts/run_listing_pipeline.py" --require-traceable --format listing-markdown --file "<TEMP_PAYLOAD.json>"
$pipelineExit = $LASTEXITCODE
```

macOS/Linux:

```sh
python_exe=$(sh "<SKILL_DIR>/scripts/find-python.sh") || exit 1
"$python_exe" -B -X utf8 "<SKILL_DIR>/scripts/run_listing_pipeline.py" --require-traceable --format listing-markdown --file "<TEMP_PAYLOAD.json>"
```

On PACKAGE_LOCATION or PACKAGE_TRANSLATION, map every field containing the component in each language. On CLAIM_COVERAGE, compare literal excerpts in the final text and translation, including line breaks. On LOCALIZED_HEADING, use the localized heading above the existing notes. Revalidate after material repairs within the three-run budget. Never remove facts or validation checks merely to clear an error.

## Output Formats

- `--format listing-markdown` (production default):
  - On failure: returns grouped repair issues and blocking clarification reasons, without repeating successful confirmation rows or emitting final copy.
  - On success: returns the deterministic conclusion, evidence summary or pending confirmation table, compact audit, selected source-language fields, and complete Chinese translations.
  - In `full_listing`: groups all five source Bullets in one copyable block, without numbering and with one blank line between Bullets, before their translations, then includes both Description languages, Description Code, ST and the compact audit.
  - In `title_highlights`: emits only the selected Title and Item Highlights pair.
- `--format markdown`: retains the complete compact audit; a user-requested detailed/full audit still follows `references/full_audit.md` and must be assembled by the model from the validated result.
- JSON output is for script diagnosis only.
- Use `scripts/kwfreq.py` only for applicable pool or benchmark work. Always run final validation.
- If no Python 3 launcher is available, apply the native-copy gate and return only a clearly labeled unverified draft.

## Payload, Encoding, and Temporary Files

- The pipeline accepts UTF-8 JSON with or without a BOM through `--file`, and JSON on stdin where shell redirection is available.
- Boolean flags must be unquoted JSON booleans, `min_count` values must be finite non-negative JSON integers, and documented collection fields must remain lists.
- Keep temporary payloads in the operating system's temporary directory and reuse source records across repairs; clean them up when the generation attempt ends, including on failure.
- On Windows, keep `-X utf8` so Chinese output is safe under legacy code pages.
- Only direct XLSX pool import uses optional openpyxl. Other paths use the standard library. Treat `FAIL` as blocking and review every `WARN` without adding filler.

## Maintenance Self-Test

After changing the skill or its scripts, run:

- macOS/Linux: `<python-launcher> -B -X utf8 "<SKILL_DIR>/scripts/selftest.py"`
- Windows PowerShell: `<python-launcher> -B -X utf8 "<SKILL_DIR>\scripts\selftest.py"`

Follow with Python compilation (`py_compile`) before using the skill for production output.
