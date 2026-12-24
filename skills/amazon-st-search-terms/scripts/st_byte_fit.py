#!/usr/bin/env python3
"""Fit Amazon backend Search Terms to an exclusive UTF-8 byte limit.

The script preserves input order, normalizes spacing/case, removes punctuation
and underscores, deduplicates words globally, and keeps only words that fit
within the requested Amazon-counted UTF-8 byte limit. Separator spaces are not
included in the Amazon-counted length.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from typing import Iterable


DEFAULT_EXCLUSIVE_LIMIT = 250


def byte_len(text: str) -> int:
    return len(text.encode("utf-8"))


# The punctuation-free output cannot faithfully express fractions, decimals
# or thread pitches. Do not silently turn a specification into unrelated words.
SPEC = re.compile(
    r"(?<!\w)(?:[a-z]*\d+(?:\s*[.,/×x⁄–-]\s*\d+)+)"
    r"(?:[a-z]+|\s+(?:inches|inch|in|mm|cm|kg|lb|oz|liter|litre|ml|ft|g|l|m)\b)?", re.I
)


def normalize_term(raw: str, excluded: list[str] | None = None) -> list[str]:
    def omit(match: re.Match) -> str:
        if excluded is not None:
            excluded.append(match.group())
        return " "

    raw = SPEC.sub(omit, raw)
    text = unicodedata.normalize("NFC", raw.strip().lower())
    text = re.sub(r"_+", " ", text)
    text = re.sub(r"[^\w\s-]", " ", text, flags=re.UNICODE)
    text = text.replace("-", " ")
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        return []
    return [word for word in text.split(" ") if word]


def fit_terms(raw_terms: Iterable[str], limit: int) -> dict[str, object]:
    seen: set[str] = set()
    kept: list[str] = []
    removed: list[str] = []
    counted_bytes = 0
    excluded: list[str] = []

    for raw in raw_terms:
        for word in normalize_term(raw, excluded):
            if word in seen:
                continue
            seen.add(word)

            word_bytes = byte_len(word)
            if counted_bytes + word_bytes < limit:
                kept.append(word)
                counted_bytes += word_bytes
            else:
                removed.append(word)

    final = " ".join(kept)
    return {
        "search_terms": final,
        "amazon_counted_bytes": counted_bytes,
        "raw_utf8_bytes": byte_len(final),
        "limit_exclusive": limit,
        "remaining_counted_bytes": limit - 1 - counted_bytes,
        "kept_terms": kept,
        "removed_terms": removed,
        "specifications_for_review": excluded,
    }


def read_terms(args: argparse.Namespace) -> list[str]:
    terms: list[str] = []
    if args.stdin:
        terms.extend(line.rstrip("\n") for line in sys.stdin if line.strip())
    if args.terms:
        terms.extend(args.terms)
    if not terms:
        raise SystemExit("No terms provided. Use --terms or --stdin.")
    return terms


def main() -> None:
    for stream in (sys.stdin, sys.stdout):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="strict")
    parser = argparse.ArgumentParser(
        description="Fit Amazon Search Terms to an exclusive UTF-8 byte limit."
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=DEFAULT_EXCLUSIVE_LIMIT,
        help=(
            "Exclusive Amazon-counted UTF-8 byte limit. "
            f"Defaults to {DEFAULT_EXCLUSIVE_LIMIT}."
        ),
    )
    parser.add_argument(
        "--terms",
        nargs=argparse.REMAINDER,
        help=(
            "Candidate terms in priority order. This must be the final option; "
            "leading dashes are allowed except reserved -h, --help, --stdin, "
            "--terms, --limit and --limit=... . Use --stdin for those values. "
            "Multi-word phrases are split into words."
        ),
    )
    parser.add_argument(
        "--stdin",
        action="store_true",
        help="Read one candidate term or phrase per line from stdin.",
    )
    args = parser.parse_args()

    if args.terms:
        for token in args.terms:
            if token in {"--stdin", "--terms", "-h", "--help"} or token.startswith(
                "--limit="
            ) or token == "--limit":
                parser.error(f"{token} must appear before --terms.")

    if args.limit < 1:
        raise SystemExit("--limit must be greater than 0.")

    try:
        result = fit_terms(read_terms(args), args.limit)
    except UnicodeError:
        parser.error("Input must be UTF-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
