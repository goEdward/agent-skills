"""Bound the serialized request, not each photograph's share of it."""

import base64
import copy
import io
from dataclasses import dataclass
from pathlib import Path

from PIL import Image
from project import picture, require

DEFAULT_BYTES = 12_000_000
MAX_BYTES = 16_000_000


@dataclass(frozen=True)
class Source:
    path: Path
    role: str
    edge: int | None
    pinned: bool = False
    priority: bool = False


def references(row, state, files, keys, edge):
    """Allocate detail without changing photo order, roles or upload grants."""
    selected = row.get("priority_reference")
    if selected is None and row.get("artwork"):
        # Placements have already been checked against this shot's actual inputs.
        used = {item["source"] for item in row["artwork"]}
        if len(used) == 1:
            selected = next(iter(used))
    if selected is None and row["kind"] in ("detail", "dimensions"):
        # Only an exact, classified detail view can receive automatic priority.
        candidates = [
            k
            for k in keys[1:]
            if state.get("sources", {}).get(k, {}).get("use") == "detail"
            and state["sources"][k]["match"] == "exact"
        ]
        if len(candidates) == 1:
            selected = candidates[0]
    if selected is not None:
        require(
            selected in keys
            and state.get("sources", {}).get(selected, {}).get("match") == "exact",
            "choose a current exact product view for priority_reference",
        )
    return [
        Source(
            file,
            "secondary" if i else "primary",
            edge or (3200 if selected == key or not i else 2560),
            priority=selected == key,
        )
        for i, (key, file) in enumerate(zip(keys, files, strict=True))
    ]


def encode(source, *, compact=False, edge=None):
    # Always sample the original. Never resize a previous JPEG or flatten alpha.
    image = picture(source.path)
    limit = edge or source.edge
    if limit is not None:
        require(type(limit) is int and limit >= 1, "invalid reference size")
        image.thumbnail((limit, limit), Image.Resampling.LANCZOS)
    opaque = image.getextrema()[3] == (255, 255)
    with Image.open(source.path) as original:
        jpeg = original.format == "JPEG"
    buf = io.BytesIO()
    if not source.pinned and opaque and (jpeg or compact):
        image.convert("RGB").save(buf, "JPEG", quality=95, subsampling=0)
        mime = "image/jpeg"
    else:
        image.save(buf, "PNG")
        mime = "image/png"
    encoded = {
        "inlineData": {
            "mimeType": mime,
            "data": base64.b64encode(buf.getvalue()).decode(),
        }
    }
    details = {
        "role": source.role,
        **({"priority": True} if source.priority else {}),
        "size": list(image.size),
        "bytes": buf.tell(),
        "format": mime,
    }
    return encoded, details


def initial(sources, cache):
    photos = []
    for src in sources:
        # The caller has just verified the source hash and permissions for this batch.
        if src not in cache:
            cache[src] = encode(src)
        photos.append(cache[src])
    return [copy.deepcopy(p[0]) for p in photos], [copy.deepcopy(p[1]) for p in photos]


def fit(sources, images, details, excess, provider):
    """Keep indices stable. Favor the subject over auxiliary shots and the style pilot."""

    def wire(size):
        return 4 * ((size + 2) // 3) if provider == "gemini" else size

    order = [i for i in reversed(range(len(sources))) if not sources[i].pinned]
    # Re-encode the focal view last, except for the actual edit target.
    order.sort(key=lambda i: (sources[i].role == "edit", sources[i].priority))
    # First try a high quality JPEG without dropping pixels. Then downsample
    # progressively, always from the source and never below a usable long edge.
    for stage in ("jpeg", "balanced", "resize"):
        for i in order:
            if excess <= 0:
                return
            old = details[i]
            if stage == "jpeg" and old["format"] != "image/png":
                continue
            long_edge = max(old["size"])
            floor = (
                768
                if sources[i].role in ("primary", "edit") or sources[i].priority
                else 512
            )
            if stage == "balanced":
                floor = (
                    1600 if sources[i].priority or sources[i].role == "edit" else 1024
                )
            floor = min(long_edge, floor)
            for _ in range(5):
                current = wire(details[i]["bytes"])
                if stage != "jpeg":
                    if long_edge <= floor:
                        break
                    factor = max(0.05, 1 - (excess + 64) / current) ** 0.5
                    long_edge = max(floor, int(long_edge * min(0.95, factor)))
                img, item = encode(sources[i], compact=True, edge=long_edge)
                delta = current - wire(item["bytes"])
                if delta > 0:
                    # Multipart .png and .jpg have the same suffix length.
                    excess -= delta + len(details[i]["format"]) - len(item["format"])
                    images[i], details[i] = img, item
                if excess <= 0 or stage == "jpeg":
                    break
    require(
        excess <= 0,
        "payload exceeds limit at minimum detail; crop or remove secondary references",
    )


def batch_width(requests, entries, maximum):
    """Bound combined wire size and slow down after relay errors, without re-encoding."""
    if len(requests) <= 1:
        return maximum, []
    width = maximum
    reasons = []
    # A fixed width must fit the heaviest possible group, even after a cached hit.
    total = 0
    for i, size in enumerate(sorted((len(r[4]) for r in requests), reverse=True)):
        if i >= width:
            break
        total += size
        if i and total > 20_000_000:
            width = i
            reasons.append("combined_payload")
            break
    for origin, provider in {
        (r[1].get("origin"), r[1].get("provider")) for r in requests
    }:
        recent = [
            e
            for e in entries.values()
            if e.get("origin") == origin and e.get("provider") == provider
        ]
        recent.sort(key=lambda e: e.get("started") or 0, reverse=True)
        if any(
            e.get("status") == "unknown" and e.get("phase") != "decode"
            for e in recent[:2]
        ):
            width = 1
            reasons.append("recent_unconfirmed_response")
            break
    return width, reasons
