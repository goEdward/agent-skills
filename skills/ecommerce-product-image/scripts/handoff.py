"""Local-only candidate copies and user-selected packages. No provider calls."""

import io
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_STORED, ZipFile

from artwork import checks as artwork_checks
from PIL import Image, ImageOps
from project import config, digest, image_filename, read, require, save, sha
from recovery import candidate, optional

LIMIT = 5_000_000
TARGET = 4_900_000


def encode(image, fmt, **options):
    buffer = io.BytesIO()
    image.save(buffer, fmt, **options)
    return buffer.getvalue()


def jpeg_copy(rgb):
    for quality in range(100, 0, -1):
        data = encode(rgb, "JPEG", quality=quality, subsampling=0)
        if len(data) <= TARGET:
            return data, "JPEG", quality
    raise ValueError("cannot fit image without resizing")


def compact(source, size, *, lossless=False):
    """Check the normalized master and encode each attempt directly from it."""
    with Image.open(source, formats=["PNG", "JPEG"]) as im:
        require(
            list(im.size) == size and getattr(im, "n_frames", 1) == 1,
            "wrong image dimensions or frame count",
        )
        im.load()
        if source.stat().st_size <= LIMIT:
            return source.read_bytes(), im.format, None
        transparent = (
            "A" in im.getbands() or "transparency" in im.info
        ) and im.convert("RGBA").getchannel("A").getextrema()[0] < 255
        if im.format == "PNG":
            pixels = im if transparent else im.convert("RGB")
            data = encode(pixels, "PNG", optimize=True)
            if len(data) <= TARGET:
                return data, "PNG", None
        require(
            not transparent and not lossless,
            "over limit: preserve transparency or protected pixels",
        )
        return jpeg_copy(im.convert("RGB"))


def write_copy(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        with TemporaryDirectory(dir=path.parent) as temp:
            staging = Path(temp) / path.name
            staging.write_bytes(data)
            staging.rename(path)
    require(path.read_bytes() == data, "existing copy differs")


def storyboard(root, plan, requests):
    """Keep the actual input order and final provider prompts available before spending."""
    cards = []
    for req in requests:
        row = {
            **plan["shots"][req["slot"].split("~")[0]],
            **req.get("resolved_copy", {}),
        }
        inputs = []
        if req.get("edit_source"):
            inputs.append([req["edit_source"]["file"], "edit source"])
        for index, key in enumerate(req["references"]):
            role = (
                row.get("source_role", "product identity")
                if key == row["source"]
                else row["roles"][key]
            )
            inputs.append(
                [
                    req["finished"]["files"][index]
                    if req.get("finished")
                    else "input/" + key,
                    role,
                ]
            )
        if req.get("visual_anchor"):
            anchor = req["visual_anchor"]
            role = {
                "product": "approved product appearance",
                "product_and_style": "approved product appearance and lighting",
                "style": "approved style",
            }
            inputs.append([anchor["file"], role[anchor.get("purpose", "style")]])
        if req.get("edit_mask"):
            inputs.append(["assets/masks/" + row["edit_mask"]["file"], "edit mask"])
        cards.append(
            {
                "slot": req["slot"],
                "objective": row["objective"],
                "scene": row["scene"],
                "layout": row["layout"],
                "inputs": inputs,
                **({"finished": req["finished"]} if req.get("finished") else {}),
                **({"artwork": req["artwork"]} if req.get("artwork") else {}),
                **(
                    {"whole_variant_references": req["whole_variant_references"]}
                    if req.get("whole_variant_references")
                    else {}
                ),
                "model": req.get("model"),
                "size": row.get("size"),
                **{
                    k: req[k]
                    for k in ("requested_size", "image_size", "mobile_target")
                    if k in req
                },
                "preserve": req.get("preserve", []),
                "corrections": req.get("corrections", {}),
                "prompt": req["prompt"],
            }
        )
    path = root / "prompts" / ("storyboard-" + digest(cards)[:16] + ".json")
    save(path, cards)
    return str(path)


def validate_focus(focus):
    require(
        isinstance(focus, list)
        and len(focus) == 2
        and all(type(v) in (int, float) and 0 <= v <= 1 for v in focus),
        "invalid crop focus",
    )


def crop_copy(root, token, entry, name, device, focus=None):
    """Crop directly from the verified native frame, never from desktop pixels."""
    directory = root / "reports/ready" / token
    mobile = device == "mobile"
    receipt = directory / (device + ".json")
    if not mobile and focus is None and not receipt.exists():
        return None
    source = candidate(root, token, entry)
    native = (
        source
        if entry["native_size"] == entry["size"]
        else source.with_suffix(".native.png")
    )
    require(
        entry.get("mobile_target") == [600, 450]
        and entry.get("native_file") == native.relative_to(root).as_posix()
        and native.resolve() == root.resolve() / entry["native_file"]
        and native.stat().st_nlink == 1
        and sha(native) == entry.get("native_sha256"),
        "native A+ image changed or missing",
    )
    if focus is None:
        focus = read(receipt)["focus"] if receipt.exists() else entry["focus"]
    validate_focus(focus)
    size = entry["mobile_target"] if mobile else entry["size"]
    with Image.open(native, formats=["PNG"]) as original:
        require(list(original.size) == entry["native_size"], "wrong native dimensions")
        crop = ImageOps.fit(
            original, tuple(size), Image.Resampling.LANCZOS, centering=tuple(focus)
        )
        data, fmt, quality = jpeg_copy(crop.convert("RGB"))
    out = (
        directory
        / digest([entry["native_sha256"], device, focus])
        / (name.stem + ("-mobile.jpg" if mobile else ".jpg"))
    )
    write_copy(out, data)
    result = {
        "file": str(out),
        "size": size,
        "sha256": sha(out),
        "bytes": len(data),
        "format": fmt,
        "quality": quality,
        "focus": focus,
        "upscaled": any(a > b for a, b in zip(size, entry["native_size"])),
    }
    save(receipt, result)
    return result


def handoff(
    root,
    tokens,
    *,
    confirmation=None,
    mobile_focus=None,
    desktop_focus=None,
    checks=False,
):
    """Show exact tokens only. Never infer user approval from a successful render."""
    from selection import pilot_mismatches, verify_selection

    plan = read(root / "analysis/image_plan.json")
    entries = read(root / "logs/live.json")
    decisions = optional(root, "analysis/decisions.json")
    mode = config(root).get("review_mode", "quick")
    require(mode in ("quick", "standard", "strict"), "invalid review_mode")
    # A one-off checklist never changes project settings or weakens strict review.
    review = "standard" if checks and mode == "quick" else mode
    pack = confirmation is not None
    require(not pack or confirmation.strip(), "record user selection first")
    require(not pack or mode != "strict", "strict mode requires board and deliver")
    require(
        tokens and len(set(tokens)) == len(tokens), "specify unique candidate tokens"
    )
    from aplus import shared_slots

    selected = {entries[t]["slot"].split("~")[0] for t in tokens}
    shared = shared_slots(plan["shots"])
    for focus in (mobile_focus, desktop_focus):
        if focus is not None:
            validate_focus(focus)
    require(
        (mobile_focus is None and desktop_focus is None)
        or (not pack and len(tokens) == 1 and selected <= shared),
        "refocus one shared candidate before packing",
    )
    files = []
    cache = {}
    for token in tokens:
        entry = entries[token]
        source = (
            verify_selection(root, token, entries, plan, cache)
            if pack
            else candidate(root, token, entry)
        )
        slot = entry["slot"].split("~")[0]
        row = plan["shots"][slot]
        decision = decisions.get(token)
        require(
            entry.get("references")
            and entry.get("protected_pixels_match") is not False,
            "missing product reference or protected pixels changed",
        )
        require(
            decision is None
            or (
                decision.get("verdict") == "pass"
                and decision.get("sha256") == entry["sha256"]
            ),
            "rejected or superseded candidate",
        )
        require(entry["size"] == row["size"], "size changed")
        index = list(plan["shots"]).index(slot) + 1
        name = Path(image_filename(root, index))
        directory = root / "reports/ready" / token
        receipt = directory / (name.stem + ".json")
        policy = digest(
            [entry["sha256"], row["size"], bool(entry.get("edit_mask")), LIMIT, TARGET]
        )
        saved = read(receipt) if receipt.exists() else {}
        out = directory / name.with_suffix(
            ".png" if saved.get("format") == "PNG" else ".jpg"
        )
        if saved.get("policy") == policy and out.is_file():
            fmt, quality = saved["format"], saved["quality"]
            require(sha(out) == saved["sha256"], "ready copy changed")
        else:
            data, fmt, quality = compact(
                source, row["size"], lossless=bool(entry.get("edit_mask"))
            )
            out = directory / name.with_suffix(".png" if fmt == "PNG" else ".jpg")
            write_copy(out, data)
            with Image.open(out, formats=[fmt]) as copy:
                require(list(copy.size) == row["size"], "copy size changed")
                copy.load()
            save(
                receipt,
                {
                    "policy": policy,
                    "format": fmt,
                    "quality": quality,
                    "sha256": sha(out),
                },
            )
        # Bind the requested checks to the actual render, even after a plan edit.
        requested = (
            artwork_checks(entry.get("artwork", [])) if review != "quick" else []
        )
        if review != "quick" and entry.get("finished"):
            requested.append(
                "compare visible product to approved finished references only"
            )
        if review == "standard":
            if row["kind"] in ("main", "white", "main_lifestyle", "contents"):
                requested.append("product, quantity and background")
            if row.get("approved_labels") or row["kind"] == "dimensions":
                requested.append("labels, units and measurements")
            if row["kind"] in ("detail", "feature", "comparison", "interaction"):
                requested.append("visible facts and claims")
        if review == "strict":
            requested.append("full review")
        files.append(
            {
                "slot": entry["slot"],
                "token": token,
                "file": str(out),
                "size": entry["size"],
                "checks_requested": requested,
                "bytes": out.stat().st_size,
                "format": fmt,
                "quality": quality,
                "sha256": sha(out),
                **(
                    {"amazon_ai_people_label": "Select Amazon A+ AI-generated people disclosure"}
                    if row.get("people") == "synthetic"
                    else {}
                ),
            }
        )
        files[-1].update(
            {
                k: entry[k]
                for k in (
                    "requested_size",
                    "native_size",
                    "upscaled",
                    "resolution_warning",
                )
                if k in entry
            }
        )
        if entry.get("upscaled") and not entry.get("resolution_warning"):
            files[-1]["resolution_warning"] = (
                "Upscaled from smaller native image. Check sharpness."
            )
        if row.get("shared_mobile"):
            desktop = crop_copy(root, token, entry, name, "desktop", desktop_focus)
            if desktop:
                files[-1].update(desktop)
        if slot in shared:
            files[-1]["mobile"] = crop_copy(
                root, token, entry, name, "mobile", mobile_focus
            )
            if review != "quick":
                requested.append("check both crops for product, labels and interaction")
        elif pack and row.get("shared_mobile"):
            require(
                any(plan["shots"][s].get("mobile_for") == slot for s in selected),
                "include the selected mobile replacement",
            )
    result = {"review_mode": mode, "files": files}
    if pack:
        result["pilot_mismatches"] = pilot_mismatches(
            entries, optional(root, "analysis/series_reviews.json"), tokens
        )
        require(
            len({f["slot"].split("~")[0] for f in files}) == len(files),
            "choose one version per shot",
        )
        files.sort(key=lambda f: list(plan["shots"]).index(f["slot"].split("~")[0]))
        copies = [
            item for f in files for item in ([f, f["mobile"]] if "mobile" in f else [f])
        ]
        folder = (
            root
            / "output"
            / digest([[f.get("token", "mobile"), f["sha256"]] for f in copies])
        )
        archive = folder / Path(image_filename(root, 1)).with_suffix(".zip").name
        folder.mkdir(parents=True, exist_ok=True)
        if not archive.exists():
            with TemporaryDirectory(dir=folder) as temp:
                staging = Path(temp) / archive.name
                with ZipFile(staging, "x", compression=ZIP_STORED) as bundle:
                    for f in copies:
                        bundle.write(f["file"], Path(f["file"]).name)
                staging.rename(archive)
        with ZipFile(archive) as bundle:
            require(
                bundle.namelist() == [Path(f["file"]).name for f in copies]
                and all(
                    bundle.read(Path(f["file"]).name) == Path(f["file"]).read_bytes()
                    for f in copies
                ),
                "package changed",
            )
        result["archive"] = str(archive)
        selection = dict(result, user_selection=confirmation)
        save(
            root / "reports" / ("selection-" + digest(selection)[:16] + ".json"),
            selection,
        )
    return result
