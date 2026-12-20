# Amazon Ads Report Contract

Use this file for development, an explicitly requested full audit, or troubleshooting `review_invalid`. During normal generation, rely on `semantic_review_input.json` (`review_format_hint`) without reading this file.

## Sources of truth

- `references/decision_policy.json` owns thresholds shared by scripts and runtime instructions.
- `scripts/prepare_amazon_analysis.py` owns aggregation, economics, scope protection, actions, campaign grouping, budgets, and placement routing.
- `scripts/render_amazon_report.py` owns compact visibility and deterministic rendering.
- `report_payload.json` is the complete deterministic payload and finalizer input.
- `semantic_review_input.json` is the compact, multi-line semantic-audit view derived from `report_payload.json` for normal runtime reads.
- `report_draft.md` is the factual user-facing base and must remain unchanged except for semantic-safety corrections to negative decisions.
- `report_full.md` is audit evidence, not a second rule system.

Do not copy numeric thresholds into this contract. Update `decision_policy.json` and its contract tests instead.

## Hard stops

Stop without a partial report when required metrics or executable source-scope columns are missing, decision values are invalid, product identity is unresolved or conflicting, supplied economics are malformed, or a supplied placement report cannot be matched and validated. Multiple report ASINs are valid only when every ASIN belongs to one database product. Relay the generated `action_message`.

When product facts are missing, write reliable user-supplied facts into the configured JSON product database with `scripts/product_db.py upsert` and rerun preparation before semantic review. Facts that exist only in the conversation or an edited payload cannot satisfy `product_facts.*` evidence validation.

## Invariants

- Calculate CTR, CPC, CVR, ACoS, and ROAS from aggregate totals.
- Use only product database facts or facts supplied by the user for semantic decisions.
- Preserve converting, historical, Exact, root-protected, and scope-conflict terms from unsafe negatives.
- Use performance negatives only for originating Phrase/Broad scopes. Exact sources use bid control or scope-level pause.
- Never negate from CTR alone.
- Preserve source-language keywords. Translations are reference-only.
- Keep product/ASIN targets in a dedicated product-targeting table inside Section 2.
- Treat `action_eligibility` as the only authority for user-facing scale labels.
- Use independent daily windows first, validated cumulative subtraction second, and unresolved overlap only as protected context.
- Keep old-campaign bid changes in Section 1 and new-campaign placement structure in Section 2.
- Build every Section 1 metric and action from one complete search-term/campaign/ad-group/source-target/match-family scope; never fall back to another scope's action.

## Three-section output

Return the product confirmation line followed by exactly these sections:

1. `搜索词表现、来源与具体动作`
   - Preserve every prepared old-campaign source-scope row, metric, and bid action in `report_payload.json` and `report_full.md`; never replace a prepared source action with “无立即动作”.
   - In compact `report_draft.md`, prioritize top-performing converting terms and immediate old-campaign actions within the configured Section 1 compact limits, leaving long-tail zero-action rows in `report_full.md`.
   - Combine converting and zero-order review rows in this section.
   - Do not apply new-campaign ranking or aggregation to these rows.

2. `新广告创建建议`
   - In rebuild mode, render the prepared grouped execution table, including the compact `历史表现` reference column (cross-campaign summed orders, weighted ACoS, and weighted CPC computed from aggregate totals).
   - Put every `scale_ready` row first, then use the prepared weighted visibility order.
   - Selecting a campaign group displays every sibling with the same settings and shared budget.
   - Enforce the zero-order display caps compiled from `decision_policy.json` across Exact and Phrase combined.
   - Always retain separately bounded controlled Phrase/Auto Close tests outside the converting and zero-order visibility allowances.
   - Render product/ASIN targets in an independent table even when the grouped keyword execution table has rows; never mix them into keyword campaign groups.
   - With no reliable placement evidence, rebuild mode uses the configured neutral preload and base-bid divisor; optimize-existing omits placement output.
   - Keep detailed source evidence, original bids, placement rationale, budget basis, and stop rules in `report_full.md` only.

3. `快捷复制——否定关键词`
   - Include only source-language, semantically verified, immediately executable negatives at the smallest safe scope.
   - Keep pending isolation negatives in Section 2 with their complete validation condition.
   - Display `无` when nothing is safe to execute.
   - Follow with the unnumbered `## 关键建议` footer (1–3 deterministic, data-backed strategic takeaways covering channel/match structure, weak recurring word roots, and budget pacing) when macro data is present.

## Growth modes

- `stabilize_profit_only` blocks normal discovery. It may still carry a separately emitted, low-confidence `controlled_exploration` evidence overlay without changing the base state.
- `stabilize_with_micro_phrase` permits only emitted micro Phrase tests; keep Auto and Broad closed.
- `ready_for_controlled_discovery` may use the emitted Phrase, Auto, and Broad sequence.
- Controlled exploration never changes Exact actions, negatives, bid controls, scope protection, scale labels, or the Broad unlock rule.

## Semantic audit

Audit only candidates exposed in `semantic_review_input.json` (`actionable_candidates`, derived from `report_payload.json`'s `semantic_review`). Product facts may approve or remove a provisional negative, but may not change calculated metrics, ranking, budgets, bids, campaign groups, placement math, or unaffected draft rows. A scope conflict always preserves good scopes and blocks global negatives.

## Recovery after output failure

Stop delivery on a nonzero exit. The finalizer stages new outputs and saves byte-exact originals under the private output directory in .report-recovery before replacing any report. A failed replacement triggers independent restore attempts for all replaced files. If a restore also fails, exit 3 returns recovery_required and unresolved filenames. Preserve the directory and the first error response. A later run refuses to overwrite recovery material.

Resolve storage or permission issues first. With no writer active, copy the entire output directory to a safe local location. For restore_backup restore only the named original from .report-recovery and verify byte equality. For originally_absent move the newly created file aside. For check_cleanup or an interrupted process inspect the full set before acting. Do not assume a remaining backup belongs to an incomplete write. When uncertain, regenerate into a separate directory from the verified inputs. After verification move the recovery directory outside the output folder, rerun validation and require finalized before delivery. Never commit recovery material.

## Semantic finalization

The renderer emits a pending payload and an empty executable-negative table. The model remains the semantic authority; validation only enforces the report contract and does not claim to prove relevance.

Create a JSON object with the four required top-level fields and optional `bulk_verdicts`:

```json
{
  "schema_version": 1,
  "payload_fingerprint": "<copy payload_fingerprint from semantic_review_input.json (or semantic_review.payload_fingerprint in report_payload.json)>",
  "review_json": "semantic_review.json",
  "verdicts": [
    {
      "candidate_id": "<exact candidate_id>",
      "verdict": "approve|reject|review",
      "reason": "<nonempty semantic judgment>",
      "factual_evidence": ["product_facts.title"]
    }
  ],
  "bulk_verdicts": [
    {
      "candidate_ids": ["<non-approved actionable candidate_ids sharing one reason>"],
      "verdict": "reject|review",
      "reason": "<nonempty semantic judgment>",
      "factual_evidence": ["product_facts.title"]
    }
  ]
}
```

- Cover every actionable negative candidate (`actionable_candidates` in `semantic_review_input.json`) with exactly one decision across `verdicts` and optional `bulk_verdicts`. Unknown, duplicate, or missing actionable IDs and unknown fields are invalid.
- Every `"approve"` must appear as an individual item in `verdicts`; `bulk_verdicts` only allows `"reject"` or `"review"`.
- Non-approvable read-only context rows (`diagnostic`, `controlled_exploration`, `protected_review_only`, protected/ineligible/ASIN/Exact rows) are automatically retained as `"review"` when omitted; explicit verdicts on them are still validated and fail closed on `"approve"`.
- All four required top-level review fields (`schema_version`, `payload_fingerprint`, `review_json`, `verdicts`) must be present, including the nonempty `review_json` identifier.
- `factual_evidence` must be a nonempty list of existing, nonempty `product_facts` field references. It records the factual basis; it is not an algorithmic semantic proof.
- Only candidates explicitly classified as `negative_exact` or `negative_phrase` may be approved. Diagnostic and controlled-exploration rows cannot become negatives by default.
- Review-tier, low-sample, and every root approval require `"hard_mismatch": true`.
- A root approval also requires `supporting_terms_checked` to reproduce the complete `supporting_terms` list exactly and in order.
- Approvals fail closed for protected, converting, historical, Exact, root-protected, ASIN/product-targeting, explicitly ineligible, unknown-tier, conflicting, incomplete-scope, or non-Broad/Phrase candidates. ASIN detection uses the token/target expression itself and does not depend on optional flags. Executable Amazon keyword-negative scope is campaign/ad group; source target and match family remain validation evidence, not a narrower executable target scope.
- Conditional isolation negatives require complete engine-emitted gate data and every gate to be ready. Missing gate data never autoapproves.

Run:

```text
<python> <skill-dir>/scripts/finalize_amazon_report.py <output-directory> <review.json>
```

The finalizer validates and renders all three artifacts before replacing `report_payload.json`, `report_draft.md`, and `report_full.md`, and prints `status: "finalized"` and `approved_negative_count` to stdout so the normal runtime workflow does not need to reread `report_payload.json`. On a caught write error it attempts to restore the originals; this is synchronized application-level rollback, not a claim of crash-atomic multi-file storage. Re-running the same valid review is idempotent.

## Validation

During development or rule/script changes, run the automated contract test suite (`tests/`) to confirm the three headings, zero-order caps, placement fallback, group completeness, protected-term negative safety, semantic-review completeness, unchanged Section 1/2 content, and absence of internal display codes. During runtime report delivery, require `scripts/finalize_amazon_report.py` validation to succeed; if validation fails, do not publish the draft.
