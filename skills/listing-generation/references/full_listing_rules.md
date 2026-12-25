# Full Listing Rules

Read this reference only for `scope: full_listing`. It contains rules that do
not apply when migrating only Title and Item Highlights.

## Length And Mobile Allocation

| Field | Amazon hard limit | Mobile handling | Working target |
|---|---:|---:|---:|
| Each Bullet | 10-255 | — | answer one buyer question |
| Bullet 1 | 255 maximum | prefer 145 or less | 125-140 when evidence supports it |
| Bullet 2 | 255 maximum | prefer 165 or less | 140-160 when evidence supports it |
| Bullet 1 + 2 | — | hard maximum 320 | 270-300 |
| Bullets 3-5 | 255 maximum | — | normally 150-200 |

The combined Bullet 1 + 2 limit protects two-point mobile visibility. The
individual 145/165 values are preferred allocations, not Amazon hard limits;
exceeding either may WARN when the combined total remains within 320. Across
all five Bullets, work relevant core keywords and specific long-tail phrases
into concrete use cases and supported selling points. Once those are covered
and each buyer question is answered, keep Bullets concise even below the
working targets. Never pad or repeat terms just to reach a count.

## Bullet Points

Generate exactly five Bullets with natural lead phrases. No Bullet may end with
punctuation; use semicolons between clauses.

Keep every Bullet between 10 and 255 characters. Start with a capitalized opening and use a short `Lead: description` only when the lead adds buyer context without repeating the clause. Spell out standalone numbers 1-9 except
in names, models, and measurements; keep a space between a measurement number
and unit when marketplace-native grammar permits it. Treat these style items
as WARN-level review signals while keeping hard limits and prohibited content
as blocking rules. Keep Bullets free of Amazon-restricted bullet symbols
(`™®€…†‡¢£¥©±~°*—`) and bullet-prohibited wording (`eco-friendly`,
`antibacterial`, `bamboo`, `soy`, and their German equivalents); write verified
temperatures in Bullets without `°` or place full temperature and confirmed
Group B details in Description.

For fit-dependent parts, assign the five buyer questions in this order:

1. compatibility and purchase-error prevention
2. primary function or observable outcome
3. material and structure
4. package contents or care
5. a distinct constraint, maintenance, installation, or remaining buyer question

Give each Bullet one primary buyer question and normally two or three directly
related supports. Package lists are the narrow multi-item exception. Bullet 5
must not substantially repeat Bullet 1. When input evidence supports a specific
use case or buyer scenario, integrate it into the relevant functional Bullet
rather than appending a catch-all chain of generic scenarios; never invent
unsupported scenarios.

Before drafting, follow buyer_review.md. Distinguish a missing keyword from
a missing product fact. Discover full phrases separately from frequency.
Lock keyword choice before prose optimization. Improve naturalness by changing
the sentence, clause order, or related field placement; do not silently replace
a validated term with an easier synonym. Facts and policy remain hard gates.

For a full listing with competitor records, run `scripts/kwfreq.py` once
before drafting. First read the raw fields and nominate relevant full phrases,
attribute words and occasions. Declare observed spelling, apostrophe and
singular/plural variants explicitly (including German inflections where safe).
Never conflate different materials or uses. Write UTF-8 JSON to a temporary
file, for example:

```json
{
  "mode": "plan",
  "competitor_profiles": [{"tier":"A","brand":"","title":"Paper Stars","highlights":"For winter parties"}],
  "competitor_bullets": [["Fold the paper stars"]],
  "keyword_candidates": [{"term":"paper star","variants":["paper stars"]}]
}
```

Use empty strings or [] for missing fields. Preserve the original title,
highlights and individual Bullets for each listing. Keep C slots for discovery
only. Pass both aligned arrays unchanged into the pipeline. Without competitors
omit both and skip this step. The original bullet-only interface remains
available for historical payloads. For new runs use the plan format above
and invoke `<python-launcher> -X utf8 "<SKILL_DIR>/scripts/kwfreq.py" --file "<TEMP_KW.json>"` (without the `bullet`
subcommand; add `-X utf8` on Windows, and stdin remains supported where shell
redirection is available). Store the original Bullet records once in temporary
data and reuse them mechanically as `competitor_bullets` in the final payload,
rather than retyping or rewriting them. Preserve each Bullet boundary. The
final pipeline uses the same counting functions and recomputes the benchmark.
Skip this calculation when there is no eligible comparison data, and for
`title_highlights`; it is not an extra generation mode.

Resolve any `brand_review` items before ranking. Inspect discovery by tier and
field. Use `available_by_field` as the denominator
for each field. Count distinct A/B listings, never a sum of fields. Common phrases are review suggestions. Reject
unsupported or redundant terms and record why. Never promote a discovery-only
hit to a required placement. Use explicit variants in both passes. Preserve
the declared forms of retained candidates. Count Title and Highlights separately
from Bullet frequency. Competitor popularity does not establish search traffic.
Benchmark competitor Bullet text only. A phrase is broadly supported when
present in at least two listings and at least 60% of eligible competitors. Use
the non-zero median as the preferred lower signal and rounded non-zero mean as
the preferred upper signal. Cap a multi-token phrase at three uses and a
one-token term at six uses. A zero-frequency benchmark is informational, not a
prohibition on natural factual wording.

Treat the preferred competitor lower signal as a non-blocking review signal
whenever a draft uses the term at least once: any shortfall below the competitor
lower bound with at least one Bullet use emits a WARN rather than forcing
unnatural repetition. Only an omitted term (zero Bullet uses) without a
justified per-keyword exception remains blocking for independent benchmark
terms. Overlapping advisory terms may have zero Bullet uses. Record the affected field and
naturalness reason. Never satisfy a missing count by appending a keyword to an
unrelated buyer question.

For a justified frequency exception in `full_listing`, add only the affected
term to `draft.keywords` using its `phrase`, the unchanged benchmark `target`,
`source: "competitor"`, and `override_reason`. The reason must identify the
affected buyer question and why the normal count would make the copy repetitive,
unrelated, or unclear; it must be at least 24 characters and must not rely on SEO,
ranking, density, or filling space. For example:
`{"phrase":"side handle","target":"3","source":"competitor","override_reason":"Bullet 2 explains pouring control; repeating the handle in material, package or care adds no new buyer information"}`.
The pipeline reviews this exception as a WARN while retaining other candidates'
benchmarks and all explicit placement constraints. Review the reason yourself;
the script checks its form, not its truth. Do not lower `target` to match the
draft. User-required words and locations remain mandatory.

Keep advisory `keyword_review` terms out of mandatory counts. For explicit
`priority_keywords`, require at least one use across the
five Bullets unless `eligible_locations` explicitly restricts the term to
`Title` and/or `Item Highlights` only. Mixed plans still require a Bullet. After the first valid placement, use the term as many additional
times as distinct buyer questions naturally support; absence of another natural
placement is not a failure. Unplanned Title-only or Description-only placement
does not satisfy the requirement. Preserve the exact phrase when grammar
permits; otherwise use only declared formatting or inflection variants. Put
accepted forms in `variants`.

Plan each submitted keyword's eligible locations before drafting, using the
calculated benchmark and any explicit user placements. Verify the complete
five-Bullet draft against that plan before translation and mapping; the final
pipeline computes exact actual counts. Treat spaced, hyphenated, and joined
measurement forms such as `51 mm`, `51-mm`, and `51mm` as equivalent. Avoid
overlapping candidates that create conflicting targets for a generic root and
its longer phrase; retain the independently valuable buyer search term.

When drafting paired Title/Item Highlights backup options (at most one
recommended + two backups per `core_generation.md`), validate each complete
option with updated `listing_matches` and `translation_matches`, apply the
native-copy gate and shared repair procedure, and never attach a keyword
fragment merely to clear a count.

## Product Description

Keep source-language Description at or below 2,000 characters, including
headings, spaces, line breaks, and the fixed tips. The Chinese reference
translation does not share this limit. This is the skill's generic US/DE
generation budget, based on [Amazon's listing guidance](https://sellercentral.amazon.com/seller-forums/discussions/t/5477ea7e-c310-4c7d-be0c-d4e7ea845ee9)
(checked 2026-10-08), not verification of every category's limits. Follow any
known stricter applicable category requirement as well.

Write three to five concise feature points rather than one prose paragraph.
Add Specifications and Package Includes only when supported. Finish with
exactly these localized tips:

DE:

1. Aufgrund unterschiedlicher Bildschirme und Lichtverhältnisse kann es zu leichten Farbabweichungen kommen. Bitte beziehen Sie sich auf das tatsächliche Produkt.
2. Größenangaben dienen zur Orientierung. Geringfügige Abweichungen sind möglich.

US:

1. Due to variations in screens and lighting conditions, slight color differences may occur, which is normal. Please refer to the actual product.
2. Measurements are for reference only. Slight variations are possible.

Translate the second note as "2. 尺寸仅供参考，可能存在轻微偏差。"
Do not add a measurement method in any language.

## Full-Scope Native Copy Gate

In addition to the shared gate, confirm that every Bullet answers one distinct
buyer question, the five leads do not repeat one instruction, and Description
adds a readable summary instead of copying all five Bullets.
