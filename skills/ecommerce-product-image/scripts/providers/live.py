"""Optional, single-shot image generation. Credentials stay outside SKU data."""

import base64
import http.client
import io
import json
import re
import secrets
import ssl
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.parse import urlsplit

from PIL import Image, ImageOps
from project import asset, config, digest, job, prompt, read, require, save, sha

from providers import image_budget, masks
from providers.task import account, check_batch, check_cost_limits, task_lock

PRIVATE = Path.home() / ".config" / "agent-secrets" / "ecommerce-product-image"


# Explicit alternate selectors reuse the primary relay, credentials and protocol.
ALTERNATES = {
    "gemini_2_1": ("gemini", "gemini-nano-banana-2.1"),
    "gpt_image_2_5": ("gpt_image", "gpt-image-2.5-sunburst"),
}
SELECTORS = ("gemini", "gpt_image", *ALTERNATES)


def selector(record):
    for key, pair in ALTERNATES.items():
        if pair == (record["provider"], record["model"]):
            return key
    return record["provider"]


def profile(provider=None):
    from provider_setup import valid_origin

    settings = read(PRIVATE / "providers.json")
    selected = provider or settings["default"]
    name, alternate = ALTERNATES.get(selected, (selected, None))
    require(name in ("gemini", "gpt_image"), "invalid provider")
    spec = settings["providers"][name]
    relay = settings["providers"][settings["default"]]["base_url"] or spec["base_url"]
    require(
        spec["enabled"] is True
        and valid_origin(spec["base_url"]) == valid_origin(relay),
        "only the configured default image relay is allowed",
    )
    if alternate:
        spec = dict(spec, model=alternate)
    require(re.fullmatch(r"[\w.-]+", spec["model"]), "invalid model")
    require(
        type(spec.get("timeout_seconds")) in (int, float)
        and 0 < spec["timeout_seconds"] <= 3600,
        "invalid response timeout",
    )
    require(
        spec["protocol"] == name and spec["auth"] == {"type": "bearer"},
        "unsupported protocol",
    )
    return name, spec


class NotSent(OSError):
    """Failure proven to precede handing any POST bytes to the socket."""

    def __init__(self, phase, cause, attempts=0):
        super().__init__(phase)
        self.phase = phase
        self.cause = type(cause).__name__
        self.attempts = attempts


class ProviderError(ValueError):
    """Store the HTTP status only, never vendor error messages."""


def send(spec, path, body, content_type="application/json", *, permit=None):
    require(permit is _CHECKED, "use the validated batch coordinator")
    try:
        values = dict(
            line.split("=", 1)
            for line in (PRIVATE / "config.env")
            .read_text(encoding="utf-8-sig")
            .splitlines()
            if "=" in line and not line.startswith("#")
        )
        key = values[spec["api_key_env"]].strip()
        require(key and key.isascii() and key.isprintable(), "missing or invalid key")
        timeout = spec["timeout_seconds"]
        require(
            type(timeout) in (float, int) and 0 < timeout <= 3600,
            "invalid response timeout",
        )
        origin = urlsplit(spec["base_url"]).netloc
    except (KeyError, ValueError, OSError, AttributeError) as exc:
        raise NotSent("configuration", exc) from exc
    for attempt in (1, 2):
        try:
            conn = http.client.HTTPSConnection(origin, timeout=10)
        except (ValueError, http.client.InvalidURL) as exc:
            raise NotSent("configuration", exc) from exc
        try:
            conn.connect()
            conn.sock.settimeout(timeout)
            break
        except ssl.SSLCertVerificationError as exc:
            conn.close()
            raise NotSent("certificate", exc, attempt) from exc
        except (OSError, http.client.HTTPException) as exc:
            conn.close()
            if attempt == 2:
                raise NotSent("connect", exc, attempt) from exc
    # From here on even a write error can mean a partially transmitted POST.
    try:
        conn.request(
            "POST",
            path,
            body,
            {"Content-Type": content_type, "Authorization": "Bearer " + key},
        )
        response = conn.getresponse()
        if response.status != 200:
            detail = response.read(4096).lower()
            kind = next(
                (
                    tag
                    for tag in (
                        "quota",
                        "too large",
                        "rate limit",
                        "permission",
                        "access denied",
                        "cloudflare",
                        "forbidden",
                        "no available channel",
                        "invalid token",
                    )
                    if tag.encode() in detail
                ),
                "other",
            )
            raise ProviderError(response.status, kind)
        return json.loads(response.read(40 * 1024 * 1024))
    finally:
        conn.close()


def verified_path(root, s, k, origin):
    path = asset(root, s, k, "product")
    h = s["hashes"][k]
    grant = s["rights"].get(k, {})
    require(
        grant.get("sha256") == h and grant.get("upload_to") == origin,
        "missing hash-bound upload consent",
    )
    require(
        not any(
            v == h and n.startswith("competitor_refs/") for n, v in s["hashes"].items()
        ),
        "competitor image cannot be disguised as a product photo",
    )
    return path


def encode(root, s, k, origin, adaptive=False, edge=None, *, opaque_jpeg=False):
    return encode_image(
        verified_path(root, s, k, origin), adaptive, edge, opaque_jpeg=opaque_jpeg
    )


def encode_image(path, adaptive, edge, *, opaque_jpeg=False):
    buf = io.BytesIO()
    with Image.open(path) as im:
        clean = ImageOps.exif_transpose(im).convert("RGBA")
        clean.info.clear()
        if edge is not None:
            require(type(edge) == int and edge >= 512, "invalid reference size")
            clean.thumbnail((edge, edge), Image.Resampling.LANCZOS)
        fmt = "PNG"
        if adaptive and (
            im.format == "JPEG"
            or (
                opaque_jpeg
                and path.stat().st_size > adaptive
                and clean.getextrema()[3] == (255, 255)
            )
        ):
            clean = clean.convert("RGB")
            clean.info.clear()
            clean.save(buf, "JPEG", quality=95, subsampling=0)
            fmt = "JPEG"
        else:
            clean.save(buf, "PNG")
        # Keep the native dimensions while possible. Leave space for base64 and text.
        while adaptive and buf.tell() > adaptive:
            factor = min(0.9, (adaptive / buf.tell()) ** 0.5)
            require(min(clean.size) > 256, "reference too large")
            clean.thumbnail(
                tuple(max(1, int(v * factor)) for v in clean.size),
                Image.Resampling.LANCZOS,
            )
            buf = io.BytesIO()
            clean.save(buf, fmt, quality=95, subsampling=0)
    return {
        "inlineData": {
            "mimeType": "image/" + fmt.lower(),
            "data": base64.b64encode(buf.getvalue()).decode(),
        }
    }


RATIOS = {
    "1:1": "1024x1024",
    "3:2": "1536x1024",
    "4:3": "1536x1152",
    "16:9": "1536x864",
    "21:9": "2016x864",
    "4:1": "2304x768",
}


# Keep RATIOS for legacy requests, masks and providers without confirmed HD support.
GEMINI_2K = {
    "1:1": (2048, 2048),
    "3:2": (2496, 1664),
    "4:3": (2336, 1752),
    "16:9": (2720, 1530),
    "21:9": (3061, 1312),
    "4:1": (4096, 1024),
}
GPT_HD = {
    "1:1": (2048, 2048),
    "3:2": (2496, 1664),
    "4:3": (2304, 1728),
    "16:9": (2560, 1440),
    "21:9": (3024, 1296),
    "4:1": (3072, 1024),
}


def hd_size(name, model, ratio):
    if name == "gemini" and model == masks.HARD_MODEL:
        return GEMINI_2K[ratio]
    if name == "gpt_image" and model == "gpt-image-2.6-sunburst":
        return GPT_HD[ratio]
    return None


def payload(name, model, text, images, ratio="1:1", mask=None, *, hd=True):
    require(ratio in RATIOS, "unsupported aspect ratio")
    size = hd_size(name, model, ratio) if hd and mask is None else None
    if name == "gpt_image":
        boundary = "----CodexImage" + secrets.token_hex(16)
        fields = [
            ("model", model),
            ("prompt", text),
            ("n", "1"),
            ("size", f"{size[0]}x{size[1]}" if size else RATIOS[ratio]),
        ]
        parts = []
        for key, value in fields:
            parts.extend(
                [
                    f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode()
                ]
            )
        for index, image in enumerate(images):
            inline = image.get("inlineData", {})
            data = base64.b64decode(inline.get("data", ""), validate=True)
            mime = inline.get("mimeType", "image/png")
            ext = "jpg" if mime == "image/jpeg" else "png"
            parts.append(
                f'--{boundary}\r\nContent-Disposition: form-data; name="image[]"; filename="reference-{index + 1}.{ext}"\r\nContent-Type: {mime}\r\n\r\n'.encode()
                + data
                + b"\r\n"
            )
        if mask is not None:
            parts.append(
                f'--{boundary}\r\nContent-Disposition: form-data; name="mask"; filename="region.png"\r\nContent-Type: image/png\r\n\r\n'.encode()
                + mask
                + b"\r\n"
            )
        parts.append(f"--{boundary}--\r\n".encode())
        return (
            "/v1/images/edits" if images else "/v1/images/generations",
            b"".join(parts),
            "multipart/form-data; boundary=" + boundary,
        )
    image_config = {"aspectRatio": ratio}
    if size:
        image_config["imageSize"] = "2K"
    if mask is not None:
        require(
            name == "gemini" and model == masks.HARD_MODEL and images,
            "invalid hard mask",
        )
        with Image.open(io.BytesIO(mask)) as region:
            pixels = region.width * region.height
        image_config["imageSize"] = (
            "512" if pixels <= 512**2 else "1K" if pixels <= 1024**2 else "2K"
        )
        images = masks.gemini_parts(images, mask)
    return f"/v1beta/models/{model}:generateContent", {
        "contents": [{"role": "user", "parts": [{"text": text}, *images]}],
        "generationConfig": {
            "responseModalities": ["IMAGE"],
            "imageConfig": image_config,
        },
    }


def unpack(name, response, ratio="1:1"):
    if name == "gpt_image":
        data = response["data"][0]["b64_json"]
    else:
        parts = response["candidates"][0]["content"]["parts"]
        data = next(
            p["inlineData"]["data"]
            for p in parts
            if "inlineData" in p and not p.get("thought")
        )
    with Image.open(
        io.BytesIO(base64.b64decode(data, validate=True)),
        formats=["PNG", "JPEG", "WEBP"],
    ) as im:
        w, h = map(int, ratio.split(":"))
        expected = 3 if name == "gpt_image" and ratio == "4:1" else w / h
        require(
            min(im.size) >= 256
            and max(im.size) <= 8192
            and im.width * im.height <= 25000000
            and abs(im.width / im.height / expected - 1) < 0.035,
            "unexpected image dimensions",
        )
        result = im.convert("RGBA")
        result.info.clear()
        return result


def directions(row, *, legacy=False):
    if row.get("revision"):
        return [""]
    values = row.get("variants")
    if values is None and not legacy:
        return [""]
    if values is None:
        extras = {"hero": 2, "important": 1, "standard": 0}[
            row.get("priority", "standard")
        ]
        return [
            "",
            *[
                "Show more environmental context with restrained supporting props.",
                "Use closer framing with soft directional lighting to emphasize finish.",
            ][:extras],
        ]
    require(
        isinstance(values, list)
        and 1 <= len(values) <= 3
        and all(isinstance(x, str) and x.strip() for x in values)
        and len({x.strip().casefold() for x in values}) == len(values),
        "provide one to three distinct shot directions",
    )
    return values


def pilot_reference(root, slot, row, name, spec, cache):
    """Return the approved candidate and whether its pixels may be attached."""
    from recovery import optional
    from selection import eligible, pilot_facts, verify_selection

    from providers.preflight import pilot_for

    group = "aplus" if slot.startswith("A-PLUS") else "listing"
    active = [
        (token, review)
        for token, review in optional(root, "analysis/series_reviews.json").items()
        if review.get("approved_for", review.get("anchor_for")) == group
    ]
    if not active:
        return None, False
    require(len(active) == 1, "select exactly one approved pilot")
    token, review = active[0]
    require(re.fullmatch("[a-f0-9]{64}", token), "invalid pilot token")
    entries = read(root / "logs/live.json")
    entry = entries[token]
    plan = read(root / "analysis/image_plan.json")
    base = slot.split("~")[0]
    pilot = pilot_for(plan, base)
    if base == pilot and (slot == pilot or "use_style" in row or "~" in entry["slot"]):
        return None, False
    require(
        entry["slot"].split("~")[0] == pilot
        and review.get("approved") is True
        and str(review.get("notes") or "").strip()
        and entry["sha256"] == review.get("sha256"),
        "approve a current pilot with evidence",
    )
    eligible(root, token, entry)
    require(
        review.get("product_facts") == pilot_facts(root, plan["shots"][pilot]),
        "reconfirm pilot appearance after product corrections",
    )
    use = row.get(
        "use_style", review.get("anchor_for") == group and "approved_for" not in review
    )
    require(type(use) is bool, "use_style must be boolean")
    product = row.get("use_product_pilot", False)
    require(type(product) is bool, "use_product_pilot must be boolean")
    if product or use:
        allowed = review.get("edit_models", [])
        require(
            not entry.get("visual_anchor")
            and (not product or review.get("product_for") == group)
            and (not use or review.get("anchor_for") == group)
            and entry["origin"] == review.get("upload_to") == spec["base_url"]
            and (
                (entry["provider"] == name and entry["model"] == spec["model"])
                or (
                    row.get("revision")
                    and isinstance(allowed, list)
                    and spec["model"] in allowed
                )
            ),
            "pilot model or upload consent mismatch",
        )
    key = ("approved", token, entry["sha256"])
    if key not in cache:
        if "recipe_hash" in entry or "use_style" in plan["shots"][pilot]:
            verify_selection(root, token, entries, plan, cache)
        else:
            from recovery import candidate

            candidate(root, token, entry)
            original = prepare(
                root, entry["slot"], selector(entry), original=True, anchor_cache=cache
            )
            require(
                original[0] == token and original[5] == entry["size"],
                "pilot design changed",
            )
        cache[key] = {"token": token, "sha256": entry["sha256"], "file": entry["file"]}
    if product:
        return dict(cache[key], purpose="product_and_style" if use else "product"), True
    return cache[key], use


def prepare(root, slot, provider=None, *, original=False, anchor_cache=None):
    """Rebuild prior encodings only to locate existing ledger entries."""
    ledger = root / "logs/live.json"
    cached = read(ledger) if ledger.exists() else {}
    versions = {
        r.get("encoding_version", 1) for r in cached.values() if r.get("slot") == slot
    }
    if anchor_cache is None:
        anchor_cache = {}
    for version in (1, 2, 3, 4):
        if version != 4 and version not in versions:
            continue
        result = _prepare(root, slot, provider, original, anchor_cache, version, cached)
        if version == 4 or result[0] in cached:
            return result


def _prepare(root, slot, provider, original, anchor_cache, version, cached):
    name, spec = profile(provider)
    base, sep, index = slot.partition("~")
    require(not sep or index in ("2", "3"), "invalid variant")
    s, row = job(root, base, cache=anchor_cache)
    licensed = "asset" in row.get("revision", {})
    if licensed:
        require(
            name == "gpt_image" and provider == "gpt_image" and not original,
            "licensed edits require explicit --provider gpt_image on the authorized relay",
        )
    compact = version >= 2
    choices = directions(row, legacy=not compact)
    n = int(index or "1")
    require(n <= len(choices), "unplanned variant")
    row = dict(row, variant_direction=choices[n - 1])
    cfg = config(root)
    route = row["route"]
    require(route in ("B", "C", "D"), "generation requires route B/C/D")
    ratio = row.get("ratio", "1:1")
    require(ratio in RATIOS, "unsupported aspect ratio")
    rw, rh = map(int, ratio.split(":"))
    target = row["size"][0] / row["size"][1]
    require(
        row.get("shared_mobile") or 0.79 <= target / (rw / rh) <= 1.25,
        "choose a nearer source aspect ratio",
    )
    focus = row.get("focus", [0.5, 0.5])
    require(
        isinstance(focus, list)
        and len(focus) == 2
        and all(type(x) in (float, int) and 0 <= x <= 1 for x in focus),
        "invalid crop focus",
    )
    if name == "gpt_image" and ratio == "4:1":
        row["ratio"] = "3:1"
    require(
        not row.get("panel_source")
        and not row.get("background")
        and not row.get("mask"),
        "extra inputs unsupported",
    )
    refs = [] if route == "B" else [row["source"], *row["roles"]]
    require(
        all(
            k.startswith(("self_photos/", "supplier_photos/"))
            or k in s.get("finished_paths", {})
            for k in refs
        ),
        "competitors are for local analysis only",
    )
    require(not refs or cfg["allow_upload"] is True, "uploads disabled")
    pilot, attach_pilot = (
        (None, False)
        if original or not refs or row.get("finished")
        else pilot_reference(root, slot, row, name, spec, anchor_cache)
    )
    anchor = pilot if attach_pilot else None
    target_image = None
    if licensed:
        from revisions import licensed_source

        target_image = licensed_source(
            root, slot, row, s, spec["base_url"], spec["model"]
        )
    elif "revision" in row:
        from revisions import edit_source

        target_image = edit_source(root, slot, row, spec["base_url"])
    count = len(refs) + int(bool(anchor)) + int(bool(target_image))
    require(
        count <= 3,
        "edit target, product references and pilot must fit three inputs",
    )
    if anchor:
        row["_anchor_index"] = count
    ceiling = cfg.get(
        "max_request_bytes", 1_500_000 if version < 3 else image_budget.DEFAULT_BYTES
    )
    require(
        type(ceiling) is int and 128_000 <= ceiling <= image_budget.MAX_BYTES,
        "invalid encoded request limit",
    )
    row["_use_composition"] = compact
    copy_fields = {}
    text = prompt(root, slot, s, row, resolved_copy=copy_fields)
    edge = row.get("reference_edge")
    files = [verified_path(root, s, k, spec["base_url"]) for k in refs]
    if version >= 3:
        require(
            edge is None or (type(edge) is int and edge >= 512),
            "invalid reference size",
        )
        sources = image_budget.references(row, s, files, refs, edge)
        if target_image:
            sources.insert(
                0,
                image_budget.Source(
                    root / target_image["file"],
                    "edit",
                    None,
                    bool(row.get("edit_mask")),
                ),
            )
        if anchor:
            sources.append(
                image_budget.Source(
                    root / anchor["file"], anchor.get("purpose", "style"), edge or 2000
                )
            )
        images, details = image_budget.initial(sources, anchor_cache)
    else:
        if compact:
            overhead = len(text.encode("utf8")) + 16384
            available = ceiling - overhead
            if name == "gemini":
                available = available * 3 // 4
            per_ref = available // max(1, count)
            require(per_ref > 0, "shorten prompt or remove a reference")
            if edge is None:
                edge = 1440
        else:
            per_ref = (
                14_500_000 // max(1, count)
                if anchor or target_image or row.get("art_direction")
                else 0
            )
        images = [
            encode_image(path, per_ref, edge, opaque_jpeg=compact) for path in files
        ]
        if target_image:
            image = encode_image(
                root / target_image["file"],
                per_ref,
                None,
                opaque_jpeg=compact and not row.get("edit_mask"),
            )
            images.insert(0, image)
        if anchor:
            cache_key = (anchor["token"], per_ref, edge, compact)
            if cache_key not in anchor_cache:
                anchor_cache[cache_key] = encode_image(
                    root / anchor["file"], per_ref, edge, opaque_jpeg=compact
                )
            images.append(anchor_cache[cache_key])
    mask = None
    if row.get("edit_mask"):
        require(target_image, "mask requires an explicit edit source")
        mask = masks.encode_mask(
            root, row["edit_mask"], target_image, images[0], name, spec
        )

    def serialize():
        path, params, content_type = (
            payload(name, spec["model"], text, images, ratio, mask, hd=version >= 4)
            if name == "gpt_image"
            else (
                *payload(
                    name, spec["model"], text, images, ratio, mask, hd=version >= 4
                ),
                "application/json",
            )
        )
        body = (
            params
            if isinstance(params, bytes)
            else json.dumps(params, ensure_ascii=False).encode()
        )
        return path, params, body, content_type

    path, params, body, content_type = serialize()
    if version >= 3 and len(body) > ceiling:
        image_budget.fit(sources, images, details, len(body) - ceiling, name)
        path, params, body, content_type = serialize()
    info = {
        "slot": slot,
        "provider": name,
        "model": spec["model"],
        "origin": spec["base_url"],
        "references": refs,
    }
    if "finished" in row:
        info["finished"] = {
            "binding": digest(row["finished"]),
            "files": [s["finished_paths"][k] for k in refs],
            "keep_style": row["finished"]["style"],
            "edit_base": bool(row["finished"]["edit"] and not row.get("revision")),
        }
    if version >= 4:
        requested = hd_size(name, spec["model"], ratio) if mask is None else None
        if requested:
            info["requested_size"] = list(requested)
            if name == "gemini":
                info["image_size"] = "2K"
        if row.get("shared_mobile"):
            info["mobile_target"] = [600, 450]
    if licensed:
        require(path == "/v1/images/edits", "wrong GPT edit endpoint")
        info["endpoint"] = path
    if "artwork" in row:
        from artwork import placements

        info["artwork"] = placements(s, row)
    if copy_fields:
        info["resolved_copy"] = copy_fields
    variants = [
        k for k in refs if s.get("sources", {}).get(k, {}).get("match") == "variant"
    ]
    if variants:
        info["whole_variant_references"] = variants
    if compact:
        info["encoding_version"] = version
    if version >= 3:
        info["encoded_inputs"] = details
    if target_image:
        if mask is not None:
            info["edit_mask"] = row["edit_mask"]["sha256"]
            if name == "gemini":
                info["mask_mode"] = "gemini_hard"
                info["mask_file"] = row["edit_mask"]["file"]
                info["image_size"] = params["generationConfig"]["imageConfig"][
                    "imageSize"
                ]
        info["edit_source"] = target_image
        info["corrections"] = row["revision"]["changes"]
        info["preserve"] = row["revision"]["keep"]
        if row["revision"].get("retired"):
            info["retired"] = row["revision"]["retired"]
    if anchor:
        info["visual_anchor"] = anchor
    elif pilot:
        info["pilot_review"] = {"token": pilot["token"], "sha256": pilot["sha256"]}
    if ratio != "1:1" or row["size"][0] != row["size"][1]:
        info.update(ratio=ratio, focus=focus, target=row["size"])
    # Bind the actual encoded references without the random multipart boundary.
    payload_key = [text, images, ratio] if name == "gpt_image" else params
    token = digest([root.name, info, path, payload_key])
    if not compact and name == "gpt_image" and token not in cached:
        # Older installations used original source hashes instead of encoded bytes.
        legacy = {
            "prompt": text,
            "ratio": ratio,
            "reference_hashes": [s["hashes"][k] for k in refs],
        }
        token = digest([root.name, info, path, legacy])
    if version >= 3:
        require(
            len(body) <= ceiling,
            f"payload {len(body)} exceeds {ceiling} bytes; reduce references before sending",
        )
    return token, info, spec, path, body, row["size"], text, content_type


_CHECKED = object()


def execute(root, request, *, permit=None):
    require(permit is _CHECKED, "use the validated batch coordinator")
    token, info, spec, path, body, size, _, content_type = request
    dest = root / "candidates" / "live" / (info["slot"] + "-" + token + ".png")
    start = time.monotonic()
    result = dict(
        info, status="unknown", cost=None, started=time.time(), body_bytes=len(body)
    )
    try:
        response = send(spec, path, body, content_type, permit=permit)
        result["response_seconds"] = round(time.monotonic() - start, 3)
        usage = response.get("usageMetadata", response.get("usage", {}))
        if isinstance(usage, dict):
            result["usage"] = {
                k: v
                for k, v in usage.items()
                if k
                in (
                    "promptTokenCount",
                    "totalTokenCount",
                    "candidatesTokenCount",
                    "total_tokens",
                    "input_tokens",
                    "output_tokens",
                )
                and type(v) == int
            }
        im = unpack(info["provider"], response, info.get("ratio", "1:1"))
        native_size = list(im.size)
        if info.get("mask_mode") == "gemini_hard":
            result["protected_pixels_match"] = masks.protected_pixels_match(body, im)
        original = dest
        if native_size != size:
            original = dest.with_suffix(".native.png")
            with original.open("xb") as f:
                im.save(f, "PNG")
            im = ImageOps.fit(
                im,
                tuple(size),
                Image.Resampling.LANCZOS,
                centering=tuple(info.get("focus", (0.5, 0.5))),
            )
        with dest.open("xb") as f:
            im.save(f, "PNG")
        result.update(
            status="candidate",
            file=dest.relative_to(root).as_posix(),
            sha256=sha(dest),
            size=list(im.size),
            native_file=original.relative_to(root).as_posix(),
            native_size=native_size,
            native_sha256=sha(original),
            upscaled=im.width > native_size[0] or im.height > native_size[1],
        )
        if result["upscaled"]:
            result["resolution_warning"] = (
                "Native image below delivery size. Upscaled copy, review sharpness before use. Do not auto-retry."
            )
        elif any(a < b for a, b in zip(native_size, info.get("requested_size", []))):
            result["resolution_warning"] = (
                "Native image below requested resolution. Check the relay output. Do not auto-retry."
            )
    except NotSent as exc:
        result.update(
            status="not_sent",
            phase=exc.phase,
            error=exc.cause,
            connection_attempts=exc.attempts,
            sent_bytes=0,
            action="STOP: check network, endpoint, TLS or configuration before continuing",
        )
    except Exception as exc:  # noqa: BLE001 -- preserve sibling results without exposing provider data
        result["error"] = type(exc).__name__
        result["phase"] = (
            "decode" if "response_seconds" in result else "send_or_response"
        )
        result["action"] = (
            "STOP: verify receipt and charges before continuing; do not replay"
        )
        if isinstance(exc, ProviderError) and exc.args[0] == 402:
            result["action"] = (
                "STOP: check provider balance and billing before any new request. Do not replay."
            )
        if isinstance(exc, ProviderError) and exc.args[0] == 413:
            result["action"] = (
                "STOP: provider HTTP 413; check billing and lower the encoded body limit"
            )
        if isinstance(exc, ProviderError):
            result["http_status"] = exc.args[0]
            result["reason"] = exc.args[1] if len(exc.args) > 1 else "unknown"
    result["elapsed"] = round(time.monotonic() - start, 3)
    return result


def settled(entry):
    return (
        entry["status"] == "candidate"
        or (entry["status"] == "unknown" and bool(entry.get("acknowledged_charge")))
        or (
            entry["status"] == "unknown"
            and entry.get("reserved_for_switch") is True
            and entry.get("provider") == "gemini"
        )
    )


def acknowledge(root, tokens, evidence):
    """Permit new work after explicit acceptance. Never free or replay an unknown."""
    ledger = root / "logs/live.json"
    entries = read(ledger)
    require(tokens and evidence.strip(), "record explicit user acceptance")
    for token in tokens:
        require(entries[token]["status"] == "unknown", "expected an unresolved request")
        entries[token]["acknowledged_charge"] = evidence.strip()
    save(ledger, entries)
    return {"acknowledged": len(tokens), "used": len(entries)}


def reserve_switch(root, tokens, evidence):
    """Explicitly count unresolved Gemini charges without claiming settlement."""
    ledger = root / "logs/live.json"
    entries = read(ledger)
    require(
        tokens and evidence.strip(), "record explicit approval for uncertain charges"
    )
    for token in tokens:
        e = entries[token]
        require(
            e["provider"] == "gemini" and e["status"] == "unknown", "unexpected charge"
        )
        e.update(reserved_for_switch=True, approval=evidence.strip())
    save(ledger, entries)
    return {"reserved": len(tokens), "used": len(entries)}


def dispatch(root, requests, entries, parallel):
    # One process holds the SKU lock. Only this coordinator ever writes the ledger.
    for _, info, *_ in requests:
        if info.get("edit_source"):
            require(
                len(requests) == 1, "review each same-shot edit before more submissions"
            )
            if "asset" in info["edit_source"]:
                # check_batch enforces this grant across all task versions under lock.
                continue
            attempts = sum(
                1
                for item in entries.values()
                if item.get("slot") == info["slot"]
                and item.get("edit_source", {}).get("token")
                == info["edit_source"]["token"]
            )
            require(
                attempts < min(3, config(root).get("max_rework", 3)),
                "edit limit for this source reached; inspect results before continuing",
            )
    from providers.preflight import validate_batch

    with task_lock(root):
        validate_batch(root, requests, entries, parallel)
        plan_path = root / "analysis/image_plan.json"
        plan = read(plan_path) if plan_path.exists() else None
        positions = check_batch(root, requests, shots=plan["shots"] if plan else {})
        if plan is not None:
            from selection import recipe

            recorded = []
            for token, info, *tail in requests:
                slot = info["slot"].split("~")[0]
                require(re.fullmatch("[a-f0-9]{64}", token), "invalid request token")
                record = recipe(root, plan, slot, token, info)
                save(root / "reports/recipes" / (token + ".json"), record)
                recorded.append(
                    (
                        token,
                        dict(info, recipe_hash=digest(record), **positions[token]),
                        *tail,
                    )
                )
            requests = recorded
        try:
            _run_waves(root, requests, entries, parallel, permit=_CHECKED)
        finally:
            account(root, persist=True)


def _run_waves(root, requests, entries, parallel, *, permit=None):
    require(permit is _CHECKED, "batch preflight required")
    cfg = config(root)["budget"]
    check_cost_limits(cfg)
    limit = cfg["max_images_per_task"]
    require(
        limit is None or len(entries) + len(requests) <= limit, "image budget exhausted"
    )
    require(
        all(settled(v) for v in entries.values()),
        "reconcile prior request first",
    )
    if any(e.get("reserved_for_switch") for e in entries.values()):
        require(
            all(req[1]["provider"] == "gpt_image" for req in requests),
            "reserved switch is GPT only",
        )
    require(type(parallel) == int and parallel >= 1, "parallel limit")
    folder = root / "candidates" / "live"
    folder.mkdir(parents=True, exist_ok=True)
    ledger = root / "logs/live.json"
    for token, info, *_ in requests:
        require(
            token not in entries and not any(folder.glob("*-" + token + "*.png")),
            "candidate already exists",
        )
    with ThreadPoolExecutor(max_workers=min(parallel, len(requests))) as pool:
        for start in range(0, len(requests), parallel):
            wave = requests[start : start + parallel]
            for token, info, *_ in wave:
                entries[token] = dict(info, status="unknown", cost=None)
            save(ledger, entries)
            futures = {
                pool.submit(execute, root, req, permit=_CHECKED): req[0] for req in wave
            }
            for future in as_completed(futures):
                token = futures[future]
                result = future.result()
                if result["status"] == "not_sent":
                    save(
                        root / "logs/connections" / f"{time.time_ns()}-{token}.json",
                        result,
                    )
                entries[token] = result
                save(
                    ledger,
                    {k: v for k, v in entries.items() if v["status"] != "not_sent"},
                )
            if any(entries[req[0]]["status"] != "candidate" for req in wave):
                break


def generate(root, slot, provider=None, submit=None):
    req = prepare(root, slot, provider)
    token, info = req[:2]
    ledger = root / "logs/live.json"
    entries = read(ledger) if ledger.exists() else {}
    if token in entries:
        return entries[token]
    if not submit:
        return dict(info, preview=token, prompt=req[6])
    require(submit == token, "preview changed")
    dispatch(root, [req], entries, 1)
    require(
        entries[token]["status"] == "candidate",
        entries[token].get(
            "action",
            "generation unresolved; check provider billing before further requests",
        ),
    )
    return entries[token]


def series(root, slots, mode="smart", provider=None, submit=None):
    require(
        slots and len(slots) == len(set(slots)) and mode in ("smart", "fast", "fine"),
        "check mode and unique slots",
    )
    require(all("~" not in slot for slot in slots), "pass base slots only")
    path = root / "analysis/image_plan.json"
    rows = {}
    if path.exists():
        design = read(path)
        rows = design["shots"]
        slots = [
            key
            for slot in slots
            for key in [
                slot,
                *[f"{slot}~{i}" for i in range(2, len(directions(rows[slot])) + 1)],
            ]
        ]
    cfg = config(root)["budget"]
    parallel = cfg["max_parallel_requests"]
    require(type(parallel) == int and parallel > 0, "invalid concurrency")
    ledger = root / "logs/live.json"
    entries = read(ledger) if ledger.exists() else {}
    approved = root / "analysis/series_reviews.json"
    reviews = read(approved) if approved.exists() else {}
    pending = []
    completed = {}
    tokens = []
    waiting = []
    reuse = False
    if path.exists():
        from providers.preflight import pilot_for

        pilot = pilot_for(design, slots[0])
        flags = {"finished" in rows[s.split("~")[0]] for s in slots}
        require(len(flags) == 1, "preview finished and standard shots separately")
        reuse = True in flags
        group = "aplus" if pilot.startswith("A-PLUS") else "listing"
        selected = [
            key
            for key, review in reviews.items()
            if review.get("approved_for", review.get("anchor_for")) == group
            and review.get("approved") is True
            and entries.get(key, {}).get("slot", "").split("~")[0] == pilot
        ]
        if (
            mode == "smart"
            and not reuse
            and selected
            and "use_style" in rows[pilot]
            and slots[0] == pilot
        ):
            rest = [k for k in slots if k.split("~")[0] != pilot]
            if rest:
                slots = rest
    else:
        pilot = slots[0]
        selected = []
    first_is_pilot = not reuse and slots[0] == pilot
    multi_pilot = (
        mode == "smart"
        and first_is_pilot
        and path.exists()
        and "use_style" in rows[pilot]
        and len(directions(rows[pilot])) > 1
    )
    if multi_pilot:
        slots = [k for k in slots if k.split("~")[0] == pilot]
    # One preview or submission only. Never reuse cached bytes across approvals.
    options = {"anchor_cache": {}} if path.exists() else {}
    for slot in slots:
        req = prepare(root, slot, provider, **options)
        token = req[0]
        if (
            not reuse
            and mode == "smart"
            and path.exists()
            and slot.split("~")[0] != pilot
        ):
            require(
                req[1].get("visual_anchor") or req[1].get("pilot_review"),
                "approve pilot first",
            )
        tokens.append(token)
        if token in entries:
            e = entries[token]
            require(e["status"] == "candidate", "reconcile unknown request")
            require(
                e["file"] == f"candidates/live/{slot}-{token}.png",
                "unexpected candidate path",
            )
            require(
                sha(root / e["file"]) == e.get("sha256"),
                "candidate changed or legacy candidate requires verification",
            )
            require(e["size"] == req[5], "size changed, resize cached file locally")
            completed[slot] = e["file"]
            if mode == "fine" or (
                mode == "smart"
                and first_is_pilot
                and (slot == pilot or multi_pilot)
                and not selected
            ):
                review = reviews.get(token, {})
                if (
                    review.get("approved") is not True
                    or not review.get("notes")
                    or review.get("sha256") != e["sha256"]
                ):
                    waiting.append(
                        {"slot": slot, "token": token, "sha256": e["sha256"]}
                    )
        else:
            pending.append(req)
        if (
            mode == "smart"
            and slot == slots[0]
            and first_is_pilot
            and not multi_pilot
            and (waiting or pending)
        ):
            break
        if mode == "fine" and len(pending) + len(waiting) >= min(parallel, 2):
            break
    if waiting or not pending:
        require(not submit, "no matching pending preview")
        return {"completed": completed, "review_required": waiting}
    if any(e.get("reserved_for_switch") for e in entries.values()):
        require(
            all(req[1]["provider"] == "gpt_image" for req in pending),
            "reserved switch is GPT only",
        )
    require(
        all(settled(e) for e in entries.values()),
        "reconcile prior request first",
    )
    if any(req[1].get("edit_source") for req in pending):
        require(len(pending) == 1, "preview only the shot being revised")
    reserve = cfg.get("reserve_images", 0)
    limit = cfg["max_images_per_task"]
    check_batch(root, pending, shots=rows)
    parallel, reasons = image_budget.batch_width(pending, entries, parallel)
    preview = digest(
        [slots, tokens, [req[0] for req in pending], mode, parallel, limit, reserve]
    )
    details = [
        dict(req[1], prompt=req[6], bytes=len(req[4]), token=req[0]) for req in pending
    ]
    if not submit:
        return {
            "preview": preview,
            "requests": details,
            "completed": completed,
            "parallel": min(parallel, len(pending)),
            "parallel_reasons": reasons,
            "max_body_bytes": max(len(req[4]) for req in pending),
            "reserve_images": reserve,
            "planned_including_cached": len(slots),
            "new_requests_this_wave": len(pending),
            "limit": limit,
            "already_used": len(entries),
        }
    require(submit == preview, "preview changed")
    save(root / "prompts" / ("series-" + preview + ".json"), details)
    start = time.monotonic()
    dispatch(root, pending, entries, parallel)
    return {
        "seconds": round(time.monotonic() - start, 3),
        "results": {
            req[1]["slot"]: entries.get(req[0], {"status": "not_sent"})
            for req in pending
        },
    }


def choose(root, token, evidence):
    """Stage one reviewed candidate, retaining the originals and prior decisions."""
    require(evidence.strip(), "specify visual evidence")
    if "-" in token:
        from studio import verify

        report = verify(root, token)
        base = token.rsplit("-", 1)[0]
        state, row = job(root, base)
        require(
            report["profile"] == digest(state)
            and all(report["recipe"].get(k) == v for k, v in row.items()),
            "candidate from different design",
        )
        path = root / "candidates" / (token + ".png")
    else:
        require(
            re.fullmatch("[a-f0-9]{64}", token),
            "specify candidate token and evidence",
        )
        ledger = read(root / "logs/live.json")
        record = ledger[token]
        from recovery import optional

        decision = optional(root, "analysis/decisions.json").get(token, {})
        require(
            not decision
            or (
                decision.get("verdict") == "pass"
                and decision.get("sha256") == record.get("sha256")
            ),
            "candidate rejected or superseded",
        )
        require(record["status"] == "candidate", "unresolved request")
        require(
            record.get("protected_pixels_match") is not False,
            "protected pixels changed",
        )
        slot = record["slot"]
        base = slot.split("~")[0]
        from selection import verify_selection

        path = verify_selection(
            root, token, ledger, read(root / "analysis/image_plan.json"), {}
        )
    folder = root / "candidates/selection"
    folder.mkdir(exist_ok=True)
    chosen = folder / (base + ".jpg")
    mobile = desktop = None
    if "-" not in token and record.get("mobile_target"):
        from aplus import shared_slots
        from handoff import crop_copy

        desktop = crop_copy(root, token, record, chosen, "desktop")
        if base in shared_slots(read(root / "analysis/image_plan.json")["shots"]):
            mobile = crop_copy(root, token, record, chosen, "mobile")
    if desktop:
        chosen.write_bytes(Path(desktop["file"]).read_bytes())
    else:
        with Image.open(path) as im:
            from handoff import jpeg_copy

            # Bind the strict review to the exact JPEG that will be delivered.
            chosen.write_bytes(jpeg_copy(im.convert("RGB"))[0])
    if mobile:
        paired = folder / (base + "-mobile.jpg")
        paired.write_bytes(Path(mobile["file"]).read_bytes())
        save(
            folder / (base + "-pair.json"),
            {"token": token, "desktop": sha(chosen), "mobile": sha(paired)},
        )
    decision = {
        "slot": base,
        "token": token,
        "evidence": evidence,
        "sha256": sha(chosen),
        **({"mobile_sha256": mobile["sha256"]} if mobile else {}),
    }
    save(root / "reports" / ("choice-" + digest(decision)[:16] + ".json"), decision)
    return decision
