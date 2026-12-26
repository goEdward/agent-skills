#!/usr/bin/env python3
"""Validate a semantic review and finalize the three-section Amazon report."""

from __future__ import annotations

import argparse
import copy
import importlib.util
import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any


SCRIPT_DIR = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location("render_amazon_report", SCRIPT_DIR / "render_amazon_report.py")
assert SPEC and SPEC.loader
RENDERER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(RENDERER)


class ReviewError(ValueError):
    pass


REVIEW_REQUIRED_KEYS = {"schema_version", "payload_fingerprint", "review_json", "verdicts"}
REVIEW_KEYS = REVIEW_REQUIRED_KEYS | {"bulk_verdicts"}
VERDICT_KEYS = {
    "candidate_id", "verdict", "reason", "factual_evidence", "hard_mismatch",
    "supporting_terms_checked",
}
BULK_VERDICT_KEYS = {"candidate_ids", "verdict", "reason", "factual_evidence"}
VERDICTS = {"approve", "reject", "review"}
BULK_VERDICTS = {"reject", "review"}
NEGATIVE_FAMILIES = {"negative_exact", "negative_phrase"}
ALLOWED_NEGATIVE_TIERS = {
    "negative_exact": {
        "direct_negative_exact_after_semantic_safety_check",
        "negative_candidate_review",
        "semantic_mismatch_only_low_sample",
    },
    "negative_phrase": {
        "root_negative_phrase_after_semantic_safety_check",
        "root_negative_phrase_review",
    },
}


def _text(value: Any) -> str:
    return str(value or "").strip()


def _normalized(value: Any) -> str:
    return " ".join(_text(value).casefold().split())


def _is_asin_token(value: Any) -> bool:
    text = _text(value)
    return bool(re.fullmatch(r"(?i)[a-z0-9]{10}", text) and re.search(r"\d", text))


def _looks_like_product_target(row: dict[str, Any]) -> bool:
    identity = RENDERER._semantic_identity(row)
    query = identity["query"]
    target = identity["target"]
    source_family = _normalized(row.get("source_family"))
    return bool(
        _is_asin_token(query)
        or source_family in {"product", "product_targeting", "auto_product_targeting"}
        or re.search(r"(?i)\b(?:asin|product)\s*[=:]", target)
        or _is_asin_token(target)
    )


def _scope(row: dict[str, Any]) -> tuple[str, str, str, str]:
    identity = RENDERER._semantic_identity(row)
    return tuple(identity[key] for key in ("campaign", "ad_group", "target", "match_family"))


def _resolve_product_fact(product_facts: dict[str, Any], reference: str) -> Any:
    if not reference.startswith("product_facts."):
        raise ReviewError(f"factual evidence must reference product_facts fields: {reference}")
    current: Any = product_facts
    path = reference[len("product_facts."):]
    tokens = re.findall(r"([^.\[\]]+)|\[(\d+)\]", path)
    if not tokens:
        raise ReviewError(f"unknown product_facts reference: {reference}")
    for name, index in tokens:
        if name:
            if not isinstance(current, dict) or name not in current:
                raise ReviewError(f"unknown product_facts reference: {reference}")
            current = current[name]
        else:
            position = int(index)
            if not isinstance(current, list) or position >= len(current):
                raise ReviewError(f"unknown product_facts reference: {reference}")
            current = current[position]
    if current is None or current == "" or current == [] or current == {}:
        raise ReviewError(f"empty product_facts reference: {reference}")
    return current


def _assert_review_shape(review: Any) -> dict[str, Any]:
    if not isinstance(review, dict):
        raise ReviewError("review JSON must be an object")
    unknown = set(review) - REVIEW_KEYS
    if unknown:
        raise ReviewError(f"unknown review fields: {sorted(unknown)}")
    missing = REVIEW_REQUIRED_KEYS - set(review)
    if missing:
        raise ReviewError(f"missing review fields: {sorted(missing)}")
    if review.get("schema_version") != 1:
        raise ReviewError("schema_version must be 1")
    if not _text(review.get("payload_fingerprint")):
        raise ReviewError("payload_fingerprint is required")
    if not _text(review.get("review_json")):
        raise ReviewError("review_json must be a nonempty string")
    if not isinstance(review.get("verdicts"), list):
        raise ReviewError("review JSON must contain a verdicts array")
    if "bulk_verdicts" in review and not isinstance(review.get("bulk_verdicts"), list):
        raise ReviewError("bulk_verdicts must be an array")
    return review


def _assert_bulk_verdict_shape(item: Any, product_facts: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(item, dict):
        raise ReviewError("each bulk_verdicts entry must be an object")
    unknown = set(item) - BULK_VERDICT_KEYS
    if unknown:
        raise ReviewError(f"unknown bulk_verdicts fields: {sorted(unknown)}")
    missing = BULK_VERDICT_KEYS - set(item)
    if missing:
        raise ReviewError(f"missing bulk_verdicts fields: {sorted(missing)}")
    candidate_ids = item.get("candidate_ids")
    if (
        not isinstance(candidate_ids, list)
        or not candidate_ids
        or any(not isinstance(value, str) or not value.strip() for value in candidate_ids)
    ):
        raise ReviewError("bulk_verdicts candidate_ids must be a nonempty list of nonempty strings")
    verdict = _text(item.get("verdict"))
    if verdict == "approve":
        raise ReviewError("bulk_verdicts cannot approve negatives; list approvals individually in verdicts")
    if verdict not in BULK_VERDICTS:
        raise ReviewError("bulk_verdicts verdict must be reject or review")
    reason = _text(item.get("reason"))
    if not reason:
        raise ReviewError("bulk_verdicts requires a nonempty reason")
    evidence = item.get("factual_evidence")
    if not isinstance(evidence, list) or not evidence or any(not isinstance(value, str) or not value.strip() for value in evidence):
        raise ReviewError("factual_evidence must be a nonempty list of nonempty strings")
    for reference in evidence:
        _resolve_product_fact(product_facts, reference.strip())
    return item


def _assert_verdict_shape(item: Any, product_facts: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(item, dict):
        raise ReviewError("each verdict must be an object")
    unknown = set(item) - VERDICT_KEYS
    if unknown:
        raise ReviewError(f"unknown verdict fields: {sorted(unknown)}")
    required = {"candidate_id", "verdict", "reason", "factual_evidence"}
    missing = required - set(item)
    if missing:
        raise ReviewError(f"missing verdict fields: {sorted(missing)}")
    candidate_id = _text(item.get("candidate_id"))
    verdict = _text(item.get("verdict"))
    reason = _text(item.get("reason"))
    evidence = item.get("factual_evidence")
    if not candidate_id or verdict not in VERDICTS or not reason:
        raise ReviewError("verdict requires candidate_id, approve/reject/review, and a nonempty reason")
    if not isinstance(evidence, list) or not evidence or any(not isinstance(value, str) or not value.strip() for value in evidence):
        raise ReviewError("factual_evidence must be a nonempty list of nonempty strings")
    for reference in evidence:
        _resolve_product_fact(product_facts, reference.strip())
    if "hard_mismatch" in item and not isinstance(item["hard_mismatch"], bool):
        raise ReviewError("hard_mismatch must be boolean")
    checked = item.get("supporting_terms_checked")
    if checked is not None and (
        not isinstance(checked, list)
        or any(not isinstance(value, str) or not value.strip() for value in checked)
    ):
        raise ReviewError("supporting_terms_checked must be a list of nonempty strings")
    return item


def _candidate_is_protected(payload: dict[str, Any], row: dict[str, Any]) -> str | None:
    identity = RENDERER._semantic_identity(row)
    query = _normalized(identity["query"])
    is_root = identity["candidate_kind"] == "root_cluster"
    campaign = _normalized(identity["campaign"])
    ad_group = _normalized(identity["ad_group"])
    for record in (payload.get("semantic_review") or {}).get("protection_records", []) or []:
        if not isinstance(record, dict):
            continue
        protected_term = _normalized(record.get("term"))
        if not protected_term:
            continue
        record_campaign = _normalized(record.get("campaign"))
        record_group = _normalized(record.get("ad_group"))
        if record_campaign and record_campaign != campaign:
            continue
        if record_group and record_group != ad_group:
            continue
        if protected_term == query or (is_root and query and query in protected_term):
            return _text(record.get("reason")) or "protected term"
    return None


def _validate_candidate_scope(candidate_id: str, row: dict[str, Any]) -> None:
    campaign, ad_group, target, family = _scope(row)
    if not all(_text(value) for value in (campaign, ad_group, target, family)):
        raise ReviewError(f"{candidate_id}: executable scope must include campaign, ad group, source target, and match family")
    if family not in {"broad", "phrase"}:
        raise ReviewError(f"{candidate_id}: executable negatives require original Broad/Phrase source scope")


def _validate_verdict(payload: dict[str, Any], row: dict[str, Any], verdict: dict[str, Any]) -> None:
    if verdict["verdict"] != "approve":
        return
    candidate_id = verdict["candidate_id"]
    semantic_family = _text(row.get("semantic_family"))
    if semantic_family not in NEGATIVE_FAMILIES:
        raise ReviewError(f"{candidate_id}: {semantic_family or 'unclassified'} candidates cannot become negatives")
    _validate_candidate_scope(candidate_id, row)
    identity = RENDERER._semantic_identity(row)
    if semantic_family == "negative_exact" and identity["candidate_kind"] != "search_term":
        raise ReviewError(f"{candidate_id}: Negative Exact requires a search-term candidate")
    if semantic_family == "negative_phrase" and identity["candidate_kind"] != "root_cluster":
        raise ReviewError(f"{candidate_id}: Negative Phrase requires a root candidate")
    tier = _text(row.get("negative_decision_tier"))
    if tier not in ALLOWED_NEGATIVE_TIERS[semantic_family]:
        raise ReviewError(f"{candidate_id}: unexpected negative_decision_tier {tier or '<missing>'}")
    if semantic_family == "negative_exact" and row.get("negative_source_eligible") is not True:
        raise ReviewError(f"{candidate_id}: Negative Exact requires negative_source_eligible=true")
    if row.get("negative_source_eligible") is False:
        raise ReviewError(f"{candidate_id}: explicitly ineligible negative source cannot be approved")
    if row.get("protected") or row.get("root_protected"):
        raise ReviewError(f"{candidate_id}: protected candidate cannot be approved")
    if _text(row.get("negative_decision_tier")) in {"protected_review_only", "protected"}:
        raise ReviewError(f"{candidate_id}: protected decision tier cannot be approved")
    if not RENDERER.confirmed_zero_orders(row):
        raise ReviewError(f"{candidate_id}: converting or historical candidate cannot be approved")
    if row.get("is_asin") or row.get("product_targeting") or _looks_like_product_target(row):
        raise ReviewError(f"{candidate_id}: ASIN/product target cannot become a keyword negative")
    protected = _candidate_is_protected(payload, row)
    if protected:
        raise ReviewError(f"{candidate_id}: cannot approve protected/conflicting term ({protected})")
    if row.get("global_negative_blocked"):
        raise ReviewError(f"{candidate_id}: global-negative conflict is not executable")

    requires_hard_mismatch = (
        tier in {"negative_candidate_review", "semantic_mismatch_only_low_sample", "root_negative_phrase_review"}
        or identity["candidate_kind"] == "root_cluster"
    )
    if requires_hard_mismatch and verdict.get("hard_mismatch") is not True:
        raise ReviewError(f"{candidate_id}: approval requires hard_mismatch=true")

    if identity["candidate_kind"] == "root_cluster":
        expected = row.get("supporting_terms")
        checked = verdict.get("supporting_terms_checked")
        if not isinstance(expected, list) or not expected:
            raise ReviewError(f"{candidate_id}: root candidate is missing complete supporting terms")
        if checked != expected:
            raise ReviewError(f"{candidate_id}: supporting_terms_checked must exactly match the complete supporting_terms list")
        if row.get("root_protected") or row.get("protected_source_terms"):
            raise ReviewError(f"{candidate_id}: protected root cannot be approved")
    elif "supporting_terms_checked" in verdict:
        raise ReviewError(f"{candidate_id}: supporting_terms_checked is only valid for root candidates")


def _validated_engine_negatives(payload: dict[str, Any]) -> list[dict[str, Any]]:
    approved: list[dict[str, Any]] = []
    rows = ((payload.get("sections") or {}).get("section_5") or {}).get("engine_approved_negatives") or []
    for row in rows:
        if not isinstance(row, dict):
            raise ReviewError("engine-approved negative must be an object")
        gate = row.get("engine_gate")
        if not isinstance(gate, dict):
            raise ReviewError("conditional isolation negative lacks complete engine gate data")
        required = {
            "status", "keyword", "exact_group", "minimum_days", "minimum_orders",
            "requires_profit_economics", "requires_exact_coverage", "scope", "actual_days",
            "actual_orders", "profit_economics_met", "exact_coverage_confirmed", "ready",
        }
        if required - set(gate):
            raise ReviewError("conditional isolation negative lacks complete engine gate data")
        try:
            minimum_days = float(gate.get("minimum_days"))
            actual_days = float(gate.get("actual_days"))
            minimum_orders = float(gate.get("minimum_orders"))
            actual_orders = float(gate.get("actual_orders"))
            gate_ready = (
                gate.get("status") == "ready"
                and gate.get("ready") is True
                and _text(gate.get("exact_group"))
                and minimum_days > 0
                and actual_days >= minimum_days
                and minimum_orders > 0
                and actual_orders >= minimum_orders
                and gate.get("requires_profit_economics") is True
                and gate.get("profit_economics_met") is True
                and gate.get("requires_exact_coverage") is True
                and gate.get("exact_coverage_confirmed") is True
                and _text(gate.get("scope"))
                and _text(row.get("search_term"))
            )
        except (TypeError, ValueError):
            gate_ready = False
        if not gate_ready:
            raise ReviewError("conditional isolation negative is not ready")
        term = _normalized(row.get("search_term"))
        planned = payload["sections"]["section_3"]["new_campaign_plan"]["rows"]
        if _normalized(gate["keyword"]) != term or not any(
            item.get("family") == "manual_exact" and _normalized(item.get("keyword")) == term
            and _text(item.get("campaign_group_id")) == _text(gate["exact_group"])
            for item in planned
        ):
            raise ReviewError("Missing matching exact coverage in the campaign plan")
        for record in (payload.get("semantic_review") or {}).get("protection_records", []) or []:
            if isinstance(record, dict) and _normalized(record.get("term")) == term:
                if record.get("reason") == "exact_candidate":
                    continue
                raise ReviewError("conditional isolation negative conflicts with a protected term")
        approved.append(copy.deepcopy(row))
    return approved


def validate_review(payload: dict[str, Any], review: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    if payload.get("action_required") is not None:
        raise ReviewError("Resolve action_required before finalizing the report")
    review = _assert_review_shape(review)
    semantic = payload.get("semantic_review")
    if not isinstance(semantic, dict):
        raise ReviewError("payload is missing semantic_review")
    stored = _text(semantic.get("payload_fingerprint"))
    recomputed = RENDERER.compute_payload_fingerprint(payload)
    if not stored or stored != recomputed or review.get("payload_fingerprint") != recomputed:
        raise ReviewError("payload fingerprint mismatch")
    candidates = semantic.get("candidate_terms")
    if not isinstance(candidates, list) or any(not isinstance(row, dict) for row in candidates):
        raise ReviewError("semantic candidates must be an array of objects")
    by_id: dict[str, dict[str, Any]] = {}
    for row in candidates:
        candidate_id = _text(row.get("candidate_id"))
        if not candidate_id or candidate_id in by_id:
            raise ReviewError("semantic candidates must have unique candidate_id values")
        if candidate_id != RENDERER._semantic_candidate_id(row):
            raise ReviewError(f"candidate identity mismatch: {candidate_id}")
        by_id[candidate_id] = row

    verdicts: dict[str, dict[str, Any]] = {}
    product_facts = payload.get("product_facts")
    if not isinstance(product_facts, dict) or not product_facts:
        raise ReviewError("payload requires nonempty product_facts")
    for raw in review["verdicts"]:
        item = _assert_verdict_shape(raw, product_facts)
        candidate_id = item["candidate_id"]
        if candidate_id in verdicts:
            raise ReviewError(f"duplicate verdict: {candidate_id}")
        if candidate_id not in by_id:
            raise ReviewError(f"unknown candidate_id: {candidate_id}")
        verdicts[candidate_id] = item
    for raw_bulk in review.get("bulk_verdicts") or []:
        bulk = _assert_bulk_verdict_shape(raw_bulk, product_facts)
        for raw_id in bulk["candidate_ids"]:
            candidate_id = _text(raw_id)
            if candidate_id in verdicts:
                raise ReviewError(f"duplicate verdict: {candidate_id}")
            if candidate_id not in by_id:
                raise ReviewError(f"unknown candidate_id: {candidate_id}")
            verdicts[candidate_id] = {
                "candidate_id": candidate_id,
                "verdict": _text(bulk["verdict"]),
                "reason": _text(bulk["reason"]),
                "factual_evidence": [ref.strip() for ref in bulk["factual_evidence"]],
            }
    actionable_ids = {
        candidate_id
        for candidate_id, row in by_id.items()
        if RENDERER.is_actionable_semantic_candidate(payload, row)
    }
    missing = sorted(actionable_ids - set(verdicts))
    if missing:
        raise ReviewError(f"missing verdicts: {', '.join(missing)}")
    readonly_missing = sorted((set(by_id) - actionable_ids) - set(verdicts))
    for candidate_id in readonly_missing:
        verdicts[candidate_id] = {
            "candidate_id": candidate_id,
            "verdict": "review",
            "reason": "readonly_context_auto_retained",
            "auto_retained": True,
        }
    for candidate_id, item in verdicts.items():
        _validate_verdict(payload, by_id[candidate_id], item)

    approved = _validated_engine_negatives(payload)
    # A keyword negative applies to the ad group, across all source targets.
    # This payload is already scoped to one marketplace.
    actions = {}
    for row in candidates:
        identity = RENDERER._semantic_identity(row)
        phrase = identity["candidate_kind"] == "root_cluster"
        term = row.get("root") if phrase else identity["query"]
        key = (identity["campaign"], identity["ad_group"], phrase, _normalized(term))
        actions.setdefault(key, []).append(row["candidate_id"])
    for ids in actions.values():
        accepted = [cid for cid in ids if verdicts[cid]["verdict"] == "approve"]
        if not accepted:
            continue
        if len(accepted) != len(ids):
            raise ReviewError("Conflicting reviews for one ad-group negative: " + ", ".join(ids))
        candidate_id = accepted[0]
        row = by_id[candidate_id]
        identity = RENDERER._semantic_identity(row)
        item = verdicts[candidate_id]
        approved.append({
            "negative_group": row.get("negative_group") or f"SEM-{candidate_id[4:12]}",
            "scope": "/".join((identity["campaign"], identity["ad_group"])),
            "scope_level": "ad_group",
            "source_match_family": identity["match_family"],
            "negative_type": "否定词组" if identity["candidate_kind"] == "root_cluster" else "否定精准",
            "search_term": row.get("root") if identity["candidate_kind"] == "root_cluster" else identity["query"],
            "candidate_id": candidate_id,
            **({"source_candidate_ids": ids} if len(ids) > 1 else {}),
            "reason": item["reason"],
            "factual_evidence": item["factual_evidence"],
        })

    output = copy.deepcopy(payload)
    output["sections"]["section_5"]["approved_negatives"] = approved
    output["semantic_review"]["finalization"] = {
        "status": "finalized",
        "review_json": review.get("review_json") or "semantic_review.json",
        "approved_negative_count": len(approved),
        "actionable_candidate_count": len(actionable_ids),
        "auto_retained_readonly_count": len(readonly_missing),
    }
    output["audit_decision"] = {"schema_version": 1, "verdicts": verdicts}
    output["semantic_review"]["payload_fingerprint"] = recomputed
    return output, approved


def _stage_text(path: Path, text: str) -> Path:
    fd, temp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent), text=True)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        return Path(temp_name)
    except BaseException:
        try:
            os.unlink(temp_name)
        except FileNotFoundError:
            pass
        raise


RECOVERY_DIR = ".report-recovery"


class RecoveryRequired(OSError):
    def __init__(self, reason: str, unresolved: dict[str, str]):
        super().__init__(reason)
        self.unresolved = unresolved


def _write_synchronized(files: dict[Path, str]) -> None:
    if not files:
        return
    parents = {p.parent for p in files}
    if len(parents) != 1:
        raise ValueError("Reports must share one output directory")
    recovery = parents.pop() / RECOVERY_DIR
    try:
        recovery.mkdir(mode=0o700)
    except FileExistsError as exc:
        raise RecoveryRequired("Previous recovery directory exists. Verify before retrying.", {}) from exc

    backups: dict[Path, Path | None] = {}
    staged: dict[Path, Path] = {}
    replaced: list[Path] = []
    unresolved: dict[str, str] = {}
    cleanup_errors: list[str] = []
    try:
        # Reserve recovery space before touching any live report.
        for path, text in files.items():
            staged[path] = _stage_text(path, text)
            try:
                original = path.read_bytes()
            except FileNotFoundError:
                backups[path] = None
                continue
            backup = recovery / path.name
            with backup.open("xb") as handle:
                backups[path] = backup
                handle.write(original)
                handle.flush()
                os.fsync(handle.fileno())
        for path in files:
            os.replace(staged[path], path)
            replaced.append(path)
    except BaseException as error:
        for path in replaced:
            backup = backups[path]
            try:
                if backup is None:
                    path.unlink(missing_ok=True)
                else:
                    os.replace(backup, path)
            except OSError:
                unresolved[path.name] = "originally_absent" if backup is None else "restore_backup"
        if unresolved:
            raise RecoveryRequired("Report rollback incomplete. Do not deliver.", unresolved) from error
        raise
    finally:
        # Preserve remaining backups after a double failure, including on disk-full errors.
        disposable = list(staged.values())
        if not unresolved:
            disposable.extend(b for b in backups.values() if b is not None)
        for temp_path in disposable:
            try:
                temp_path.unlink(missing_ok=True)
            except OSError:
                cleanup_errors.append(temp_path.name)
        if not unresolved:
            try:
                recovery.rmdir()
            except OSError:
                cleanup_errors.append(RECOVERY_DIR)
            if cleanup_errors:
                raise RecoveryRequired("Check report staging files before retrying.",
                                       {name: "check_cleanup" for name in cleanup_errors})


def _before_section_three(text: str) -> str:
    return text.split("\n## 3. ", 1)[0]


def finalize(output_dir: Path, review_path: Path) -> dict[str, Any]:
    if (output_dir / RECOVERY_DIR).exists():
        raise RecoveryRequired("Previous recovery directory exists. Verify before retrying.", {})
    payload_path = output_dir / "report_payload.json"
    draft_path = output_dir / "report_draft.md"
    full_path = output_dir / "report_full.md"
    payload = json.loads(payload_path.read_text(encoding="utf-8"))
    review = json.loads(review_path.read_text(encoding="utf-8-sig"))
    finalized, approved = validate_review(payload, review)
    payload_text = json.dumps(finalized, ensure_ascii=False, separators=(",", ":"))
    draft_text = RENDERER.render_report(finalized)
    full_text = RENDERER.render_full_report(finalized)
    if finalized.get("sections", {}).get("section_1") != payload.get("sections", {}).get("section_1"):
        raise ReviewError("finalization changed Section 1 data")
    if finalized.get("sections", {}).get("section_2") != payload.get("sections", {}).get("section_2"):
        raise ReviewError("finalization changed Section 2 data")
    if _before_section_three(draft_text) != _before_section_three(RENDERER.render_report(payload)):
        raise ReviewError("finalization changed rendered Section 1/2")
    if _before_section_three(full_text) != _before_section_three(RENDERER.render_full_report(payload)):
        raise ReviewError("finalization changed full-report Section 1/2")
    _write_synchronized({payload_path: payload_text, draft_path: draft_text, full_path: full_text})
    finalization = (finalized.get("semantic_review") or {}).get("finalization") or {}
    return {
        "status": finalization.get("status", "finalized"),
        "approved_negative_count": len(approved),
        "actionable_candidate_count": finalization.get("actionable_candidate_count", 0),
        "auto_retained_readonly_count": finalization.get("auto_retained_readonly_count", 0),
        "report_payload": str(payload_path),
        "report_draft": str(draft_path),
        "report_full": str(full_path),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output_dir", type=Path)
    parser.add_argument("review_json", type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(finalize(args.output_dir, args.review_json), ensure_ascii=False, indent=2))
    except RecoveryRequired as exc:
        print(json.dumps({"status": "recovery_required", "error": str(exc),
                          "recovery_dir": RECOVERY_DIR, "unresolved": exc.unresolved}, ensure_ascii=False))
        return 3
    except OSError as exc:
        print(json.dumps({"status": "io_error", "error": str(exc)}, ensure_ascii=False))
        return 2
    except ValueError as exc:
        print(json.dumps({"status": "review_invalid", "error": str(exc)}, ensure_ascii=False))
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
