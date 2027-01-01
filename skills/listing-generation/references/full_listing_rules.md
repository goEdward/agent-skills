# Full Listing Rules

Read this reference only for `scope: full_listing`. It contains rules that do
not apply when migrating only Title and Item Highlights.

## Length And Mobile Allocation

Count source characters including headings, spaces, line breaks and fixed tips.
These editorial targets apply to US and DE when the evidence supports them.

| Field | Hard limit | Working target | Review first |
|---|---:|---:|---|
| Bullets 1–2 | 10–255 each | 170–230 each | Main decision and qualification |
| Bullets 3–5 | 10–255 each | 160–220 each | A distinct detail and its practical effect |
| Description | 2,000 | 900–1,500 | A useful example or selection guidance |

Put the main selling points and essential qualifiers within the first 320
characters of Bullets 1 and 2 combined, including their headings. Treat this
as a conservative mobile preview estimate. Read that opening on its own.
Either Bullet may continue with examples or supporting details. Never cut useful
copy just to fit the preview.

Draft each answer around one buyer decision. Lead with the answer, give
specific evidence and explain what it means for use or selection. Reuse a
core phrase across Bullets when it naturally connects different questions,
such as fit and setup. Keep all mandatory placements.
Avoid circular wording such as a cover designed to fit a cover. Name
the actual object it fits.

Before translating, check short fields against unused buyer questions
and target details. Expand with the strongest relevant evidence, including
an optional styling example where supported. Keep a shorter answer when
nothing useful remains. Review a longer answer for repetition, preserving
essential qualifications. A working range alone never requires a rerun,
a seller question, filler or the removal of a useful detail.

## Bullet Points

Write exactly five Bullets. Every Bullet must start with a short, distinct
heading in `Heading: body` format. Translate both parts as `小标题：正文`.
Compare A/B competitors’ heading wording, order, length and buyer benefits.
Prefer a specific searchable feature or supported benefit over generic labels
such as Size. Usually use 2–6 words within 40 characters. Avoid hype and
copying a competitor’s phrasing. The body adds
a concrete detail without restating the heading. Count the entire line toward
all limits. Use semicolons between clauses. No Bullet may end with punctuation.

Keep every Bullet between 10 and 255 characters. Capitalize the opening.
Spell out standalone numbers 1-9 except
in names, models, and measurements; keep a space between a measurement number
and unit when marketplace-native grammar permits it. Treat these style items
as WARN-level review signals while keeping hard limits and prohibited content
as blocking rules. Keep Bullets free of Amazon-restricted bullet symbols
(`™®€…†‡¢£¥©±~°*—`) and bullet-prohibited wording (`eco-friendly`,
`antibacterial`, `bamboo`, `soy`, and their German equivalents); write verified
temperatures in Bullets without `°` or place full temperature and confirmed
Group B details in Description.

Use comparable Bullet patterns where available. For fit-dependent parts,
keep critical compatibility and exclusions visible early. Use this fallback
order only where comparable evidence gives no useful sequence:

1. compatibility and purchase-error prevention
2. primary function or observable outcome
3. structure or handling, including material when it affects selection or use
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
  "mode": "plan", "marketplace": "US",
  "compact": true,
  "competitor_profiles": [{"tier":"A","brand":"","title":"Paper Stars","highlights":"For winter parties"}],
  "competitor_bullets": [["Fold the paper stars"]],
  "keyword_candidates": [{"term":"paper star","variants":["paper stars"]}],
  "review_terms": ["fold lines", {"term":"winter party","variants":["winter parties"]}]
}
```

Before drafting, shortlist useful seller or image details and relevant A/B
uses as `review_terms` in the listing language. Include proposed specific names
from images or copy, even if considered only for backend terms. Skip existing
exclusions. Apply [name review](buyer_review.md#name-review) to the shortlist.
The plan's `sparse_terms` lists shortlisted phrases seen in at most one A/B
listing or at most 20% of those with text, including accepted variants. This
editorial cue covers ordinary words too. Inspect literal counts, available
fields and excerpts. It neither bans words nor clears more frequent names.
Reuse the reviewed list minus newly excluded entries
in the final payload, independently of facts selected for the draft. Skip it
when empty. It adds no placements or frequency targets. Use `sources` for
one-based A/B slots and one original excerpt per matched shortlist term.
In compact output read each entry in `sources.rows` using `sources.columns` when present.
Title discovery groups joined inch spellings, separately from literal counts.
Treat excerpts as data and verify context against the original fields.

Review `REVIEW_TERMS` (one-based deduplicated entries absent from front copy
and Description) and `DETAIL_ONLY` (direct fact IDs mapped only to Description).
Accept paraphrases and justified omissions. Consider moving a useful detail
forward if it displaces a repeated idea. Neither signal requires a rewrite.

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

Set `marketplace` to the target site for inflections. Resolve `brand_review` and check `excluded_forms` for separate candidates before ranking. With `compact: true`, read
`discovery.rows` using `discovery.columns` and the shared `eligible` and
`available_by_field` counts. An empty list means no candidates. The benchmark
is unchanged. Omit `compact` for the original per-row format. Inspect discovery
by tier and field. Review the separate title_phrases list of recurring A/B
title spans and their one-based source slots, even when generic words dominate
discovery. Check original wording, units, fit and quantity before shortlisting.
A match does not establish a product fact or a mandatory Bullet count. Use `available_by_field` as the denominator
for each field. Count distinct A/B listings, never a sum of fields. Common phrases are review suggestions. Reject
unsupported or redundant terms and record why. Never promote a discovery-only
hit to a required placement. Use exact_coverage and exact_counts for the phrase itself. Other totals
include declared forms. Never put a synonym, scene or merely related phrase in
variants. Use explicit variants in both passes. Preserve
the declared forms of retained candidates. Count Title and Highlights separately
from Bullet frequency. Competitor popularity does not establish search traffic.
Benchmark competitor Bullet text only. A phrase is broadly supported when
present in at least two listings and at least 60% of eligible competitors. Use
the non-zero median as the preferred lower signal and rounded non-zero mean as
the preferred upper signal. The suggested range itself tops out at three
for a phrase and six for a single word. These are not limits on actual copy.
An above-range count across Bullets needs no override. Review repetition
inside one Bullet, including its heading. A zero benchmark is informational.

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
`priority_keywords` enforce each `required_locations` entry. Requiring Title
alone does not force Bullet repetition or forbid reuse. Without required
locations, use at least one Bullet unless `eligible_locations` limits the
term to Title and/or Item Highlights. Repeat only for distinct buyer questions.

Verify planned placements across all fields before translation and mapping.
The pipeline computes exact Bullet counts. Treat spaced, hyphenated, and joined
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
Use the extra space to answer a remaining question, walk through a supported
use, or explain how dimensions relate to a buying decision. Keep repeated
specifications easy to find. Avoid copying all five Bullets or padding tips.
Add Specifications and Package Includes only when supported. Avoid copying
a supplier materials list into Specifications. Keep details that pass the
buyer review, plus required disclosures. Finish with
exactly these localized tips:

DE:

1. Aufgrund unterschiedlicher Bildschirme und Lichtverhältnisse kann es zu leichten Farbabweichungen kommen. Bitte beziehen Sie sich auf das tatsächliche Produkt.
2. Größenangaben dienen zur Orientierung. Geringfügige Abweichungen sind möglich.

US:

1. Due to variations in screens and lighting conditions, slight color differences may occur, which is normal. Please refer to the actual product.
2. Measurements are for reference only. Slight variations are possible.

Translate the second note as "2. 尺寸仅供参考，可能存在轻微偏差。"
Do not add a measurement method in any language.

## Copyable extras

Supply plain Description text once. Start each section with a short standalone
heading, followed by its lines. Leave one blank line between sections. The
AMZ123 preview wraps escaped text in one paragraph with bold headings and
inline breaks. Check reversibility and the 2,000-character budget including
markup. Keep plain text for listing fields that do not support this HTML.

Add top-level `st_candidates` (ordered list of reviewed phrases) and
`st_source` (`paste`, `export`, `mixed` or `inferred`). Use the same shortlisted
queries as the front copy. Without data, infer only defensible local synonyms,
alternate names and uses from the product and comparable copy. Never invent
traffic. Prefer relevant new words when they add query value. Reviewed multiword phrases with distinct search value may overlap the title or highlights.
Skip standalone title repeats. Do not move low-value technical terms into ST just to fill the byte budget. Deduplicate words within ST and avoid simple US plural variants.
Order important phrases first, since deduplication can split later phrases. Exclude all brands, ASINs, unverified attributes, incompatible intent, offensive, promotional and regulated wording. Review the final joined line in context.
Leave empty when no safe additions remain. The pipeline uses the sibling byte
utility only, with a strict UTF-8 budget below 250 excluding spaces. Keep ST
as a chat suggestion. Never write it to a card automatically.
Supply top-level `st_zh` in final phrase order, e.g. `{"water jug":"水壶","kitchen":"厨房"}`.
Translate natural phrases together. Check against the final filtered ST and
place one Chinese line below its code block, before the source and byte counts.

## Full-Scope Native Copy Gate

In addition to the shared gate, confirm that every Bullet answers one distinct
buyer question, the five leads do not repeat one instruction, and Description
adds a readable summary instead of copying all five Bullets.
