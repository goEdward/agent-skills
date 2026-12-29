"""Local, non-generative compositing and reproducible preflight."""

from html import escape
from pathlib import Path

import cv2
import numpy as np
from fidelity import assess
from PIL import Image, ImageCms, ImageDraw, ImageFilter, ImageFont, ImageOps
from project import (
    HOME,
    MIXED,
    asset,
    config,
    digest,
    job,
    picture,
    prompt,
    read,
    require,
    save,
    sha,
)

SRGB = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
SAMPLE = Image.Resampling.LANCZOS


def matte(im, method, row):
    if method == "alpha":
        mask = im.getchannel("A")
        require(mask.getextrema()[0] == 0, "no transparent background")
        return mask
    rgb = np.array(im.convert("RGB"))
    if method == "white":
        # Only for verified uniform white backgrounds. Keep disconnected holes.
        lo, hi = row.get("white_range", [4, 22])
        require(0 <= lo < hi <= 255, "white range")
        d = 255.0 - rgb.min(axis=2)
        opacity = np.clip((d - lo) / (hi - lo), 0, 1)
        return Image.fromarray(np.rint(opacity * 255).astype("uint8"))
    require(method == "grabcut", "choose alpha, white, grabcut or a verified mask")
    scale = min(1, 1400 / max(im.size))
    small = cv2.resize(rgb, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    h, w = small.shape[:2]
    x, y, r, b = row.get("box", [0.02, 0.02, 0.98, 0.98])
    require(
        0 <= x < r <= 1 and 0 <= y < b <= 1 and (r - x) * (b - y) < 1,
        "normalized GrabCut box",
    )
    labels = np.zeros((h, w), np.uint8)
    cv2.setRNGSeed(1)
    cv2.grabCut(
        small,
        labels,
        (int(x * w), int(y * h), int((r - x) * w), int((b - y) * h)),
        None,
        None,
        5,
        cv2.GC_INIT_WITH_RECT,
    )
    return (
        Image.fromarray((labels % 2) * 255)
        .resize(im.size, Image.Resampling.BILINEAR)
        .filter(ImageFilter.GaussianBlur(0.55))
    )


def grayscale_mask(path):
    im = picture(path)
    r, g, b, a = im.split()
    require(
        a.getextrema() == (255, 255) and r.tobytes() == g.tobytes() == b.tobytes(),
        "mask must be opaque grayscale",
    )
    return r


def cutout(root, s, row):
    source = asset(root, s, row["source"])
    method = row.get("matte", "alpha")
    mask_path = asset(root, s, row["mask"], "mask") if row.get("mask") else None
    dust = asset(root, s, row["dust"], "mask") if row.get("dust") else None
    if dust:
        require(row.get("dust_verified") is True, "verify dust vs real marks first")
    recipe = [
        sha(dust) if dust else None,
        sha(source),
        sha(mask_path) if mask_path else method,
        row.get("white_range"),
        row.get("box"),
        row.get("gains"),
        row.get("ev"),
        "0.1",
    ]
    key = digest(recipe)
    path = root / "assets/cutouts" / (key + ".png")
    receipt = path.with_suffix(".json")
    if receipt.exists() and path.exists() and read(receipt)["sha"] == sha(path):
        return picture(path), key
    im = picture(source)
    if mask_path:
        mask = grayscale_mask(mask_path)
        require(mask.size == im.size, "mask dimensions after EXIF orientation")
    else:
        mask = matte(im, method, row)
    require(mask.getbbox() and mask.getextrema()[0] == 0, "empty or unsegmented mask")
    if row.get("gains") or row.get("ev"):
        gains = np.asarray(row.get("gains", [1, 1, 1]))
        ev = row.get("ev", 0)
        require(
            gains.shape == (3,)
            and np.all((gains >= 0.8) & (gains <= 1.2))
            and abs(ev) <= 1,
            "excessive correction",
        )
        a = np.array(im.convert("RGB"), dtype=np.float32) / 255
        lin = np.where(a <= 0.04045, a / 12.92, ((a + 0.055) / 1.055) ** 2.4)
        lin = np.clip(lin * gains.astype("float32") * 2**ev, 0, 1)
        im = Image.fromarray(
            np.rint(
                np.where(
                    lin <= 0.0031308, 12.92 * lin, 1.055 * lin ** (1 / 2.4) - 0.055
                )
                * 255
            ).astype("uint8")
        )
    if dust:
        spots = np.array(grayscale_mask(dust))
        area = np.array(mask)
        require(
            spots.shape == area.shape and np.all((spots == 0) | (spots == 255)),
            "binary dust matte required",
        )
        safe = cv2.erode((area == 255).astype("uint8"), np.ones((9, 9), np.uint8))
        require(
            not np.any((spots > 0) & (safe == 0))
            and 0 < np.count_nonzero(spots) <= 0.002 * safe.sum(),
            "restrict dust to small opaque interior spots",
        )
        before = np.array(im.convert("RGB"))
        after = cv2.inpaint(before, spots, 3, cv2.INPAINT_TELEA)
        im = Image.fromarray(np.where((spots > 0)[:, :, None], after, before))
        im.save(root / "assets/retouched" / (key + ".png"))
    im.putalpha(mask)
    im.save(path)
    mask.save(root / "assets/masks" / (key + ".png"))
    save(receipt, {"sha": sha(path), "recipe": recipe})
    return im, key


def annotate(im, row, facts, font_path=None):
    w, h = im.size
    x, y, r, b = row["bounds"]
    unit = min(w, h)
    draw = ImageDraw.Draw(im)
    ink = row.get("ink", "#162D42")
    require(
        isinstance(ink, str)
        and len(ink) == 7
        and ink[0] == "#"
        and all(c in "0123456789abcdefABCDEF" for c in ink[1:]),
        "hex color",
    )
    svg = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">',
        f'<image href="base.png" width="{w}" height="{h}"/>',
    ]
    labels = []

    def label(cx, cy, value, size, max_width):
        text = str(value)
        require(text.strip() and text.isprintable(), "single line printable text")
        require(text.isascii() or font_path, "supply licensed font for non-ASCII")
        font = (
            ImageFont.truetype(str(font_path), size)
            if font_path
            else ImageFont.load_default(size=size)
        )
        box = draw.textbbox((cx, cy), text, font=font, anchor="mm")
        require(
            box[2] - box[0] <= max_width
            and box[0] >= 0
            and box[2] < w
            and box[1] >= 0
            and box[3] < h,
            "text exceeds safe area",
        )
        draw.text((cx, cy), text, font=font, fill=ink, anchor="mm")
        svg.append(
            f'<text x="{cx}" y="{cy}" fill="{ink}" font-size="{size}" font-family="{escape(font.getname()[0])}" text-anchor="middle" dominant-baseline="central">{escape(text)}</text>'
        )
        labels.append(text)

    def line(x1, y1, x2, y2):
        width = max(2, round(unit * 0.0025))
        draw.line((x1, y1, x2, y2), fill=ink, width=width)
        svg.append(
            f'<path d="M{x1} {y1} L{x2} {y2}" fill="none" stroke="{ink}" stroke-width="{width}"/>'
        )

    if row["kind"] == "dimensions":
        require(
            row.get("orthogonal") is True
            and row.get("axis") in ("width", "height", "both"),
            "verify frontal view and measured axis",
        )
        axes = ("width", "height") if row["axis"] == "both" else (row["axis"],)
        for axis in axes:
            require(
                axis in facts
                and isinstance(facts[axis], str)
                and any(c.isdigit() for c in facts[axis]),
                "missing verified measurement with unit",
            )
            import re

            require(
                re.fullmatch(
                    r"(?:[0-9]+(?:[.,][0-9]+)?|(?:[0-9]+ )?[1-9][0-9]*/[1-9][0-9]*) *(mm|cm|m|in|ft)",
                    facts[axis],
                ),
                "check dimension and unit",
            )
            require(
                any(c in "123456789" for c in facts[axis].split("/")[0]),
                "zero measurement",
            )
            tick = int(0.012 * unit)
            if axis == "width":
                cy = b + 3 * tick
                line(x, cy, r, cy)
                for cx in (x, r):
                    line(cx, cy - tick, cx, cy + tick)
                label(
                    (x + r) // 2, cy + 5 * tick, facts[axis], int(0.044 * unit), 0.7 * w
                )
            else:
                cx = r + 3 * tick
                line(cx, y, cx, b)
                for cy in (y, b):
                    line(cx - tick, cy, cx + tick, cy)
                label(
                    cx + int(0.1 * unit),
                    (y + b) // 2,
                    facts[axis],
                    int(0.033 * unit) if len(facts[axis]) > 8 else int(0.04 * unit),
                    0.19 * unit,
                )
    if row.get("caption_key"):
        x0, y0, x1, y1 = region(
            row.get("caption_box", [0.06, 0.04, 0.94, 0.16]), im.size
        )
        label(
            (x0 + x1) // 2,
            (y0 + y1) // 2,
            facts[row["caption_key"]],
            max(1, min(int(0.054 * unit), int(0.68 * (y1 - y0)))),
            x1 - x0,
        )
    return "\n".join(svg + ["</svg>"]), labels


def check(path, folder=None, row=None):
    with Image.open(path) as file:
        fmt, mode = file.format, file.mode
        tagged = bool(file.info.get("icc_profile"))
        file.verify()
    im = picture(path)
    rgb = np.array(im.convert("RGB"))
    w, h = im.size
    errors = []
    if not np.any(rgb != rgb[0, 0]):
        errors.append("blank")
    report = {
        "size": [w, h],
        "aspect": w / h,
        "mode": mode,
        "format": fmt,
        "icc": tagged,
        "bytes": path.stat().st_size,
        "alpha": im.getchannel("A").getextrema()[0] != 255,
        "sha256": sha(path),
        "errors": errors,
        "sharpness": round(
            cv2.Laplacian(cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY), cv2.CV_32F)
            .var()
            .item(),
            2,
        ),
        "border_white": float(
            (np.concatenate((rgb[0], rgb[-1], rgb[:, 0], rgb[:, -1])) == 255)
            .all(axis=1)
            .mean()
        ),
    }
    if folder:
        if [w, h] != row["size"]:
            errors.append("size")
            return report
        if mode != "RGB" or not tagged or fmt != "PNG":
            errors.append("format")
        mask = np.array(Image.open(folder / "mask.png").convert("L"))
        bound = Image.fromarray((mask > 12).astype("uint8")).getbbox()
        if not bound:
            errors.append("empty mask")
            return report
        x, y, r, b = bound
        occupancy = max((r - x) / w, (b - y) / h)
        report.update(
            bounds=bound, occupancy=occupancy, empty_fraction=float((mask == 0).mean())
        )
        if x == 0 or y == 0 or r == w or b == h:
            errors.append("crop")
        if row["kind"] in ("main", "white"):
            if (rgb[mask == 0] != 255).any():
                errors.append("background")
            if row["kind"] == "main" and row["market"].lower().startswith("amazon"):
                if occupancy < 0.85:
                    errors.append("coverage")
                if max(w, h) < 1000:
                    errors.append("internal_zoom_target")
        layer = np.asarray(Image.open(folder / "subject.png"))
        if not np.array_equal(mask, layer[:, :, 3]):
            errors.append("silhouette")
        protected = np.array(Image.open(folder / "protected.png")) > 0
        report["protected_pixels"] = int(protected.sum())
        report["changed_pixels"] = int(
            ((layer[:, :, :3] != rgb).any(axis=2) & protected).sum()
        )
        if report["changed_pixels"]:
            errors.append("product")
        report["translucent_fraction"] = float(
            ((mask > 0) & (mask < 255)).sum() / np.count_nonzero(mask)
        )
        if report["translucent_fraction"] > 0.05:
            report["warning"] = (
                "substantial partial alpha; verify against dark and light plates"
            )
        if not protected.any():
            report["warning"] = "no opaque core; inspect transparency"
    return report


def region(box, size):
    x, y, r, b = [round(a * d) for a, d in zip(box, size * 2, strict=True)]
    require(x < r and y < b, "region too small")
    return x, y, r, b


def fit_region(im, box, size):
    x, y, r, b = region(box, size)
    scaled = ImageOps.contain(im, (r - x, b - y), SAMPLE)
    return scaled, ((x + r - scaled.width) // 2, (y + b - scaled.height) // 2)


def render(root, slot, font=None, *, white=False):
    s, row = job(root, slot)
    require(0 <= row.get("round", 0) <= config(root)["max_rework"], "rework limit")
    cfg = config(root)
    if white:
        require(
            slot == "MAIN" and row["kind"] in MIXED,
            "white alternate requires a mixed main",
        )
        row = {
            k: v
            for k, v in row.items()
            if k
            in (
                "source",
                "size",
                "matte",
                "mask",
                "box",
                "white_range",
                "dust",
                "dust_verified",
                "ev",
                "gains",
                "ready",
            )
        }
        row.update(
            kind="main",
            mode="Strict",
            route="A",
            roles={},
            scene="Pure white",
            layout="Product centered at 90% of frame",
            objective="Show only the included product",
            edit="white background only",
        )
    mixed = row["kind"] in MIXED
    effect = row["kind"] == "effect" or row.get("full_photo", False)
    if mixed or effect:
        require(
            not any(
                row.get(k)
                for k in (
                    "background",
                    "shadow",
                    "color",
                    "rotate",
                    "mask" if effect else "caption_key",
                )
            ),
            "preserve verified photo on white",
        )
    if mixed:
        require(row.get("panel_source"), "supply your own in-use or effect photo")
    require(row["route"] not in ("D", "F"), "use mock or external reviewed render")
    require(
        not row.get("repair") or row.get("change"), "document the changed parameter"
    )
    row = dict(row, market=cfg["market"], language=cfg["language"])
    if row["kind"] == "a-plus":
        require(row.get("module"), "confirm module")
    strict = row["kind"] in ("main", "white")
    if strict:
        require(
            not any(
                row.get(k)
                for k in (
                    "background",
                    "shadow",
                    "caption_key",
                    "rotate",
                    "color",
                    "center",
                )
            ),
            "white image constraints",
        )
    if row["route"] in ("B", "C") and row["kind"] != "main_lifestyle":
        require(
            row.get("background") or row.get("color"),
            "supply approved background or explicit solid study",
        )
    rot = row.get("rotate", 0)
    require(
        not rot or (row["mode"] == "Conservative" and abs(rot) <= cfg["angle_limit"]),
        "rotation not allowed",
    )
    if effect:
        im = picture(asset(root, s, row["source"]))
        key = None
    else:
        im, key = cutout(root, s, row)
    source_mask = im.getchannel("A")
    box = source_mask.getbbox()
    require(box, "empty source image")
    clipped = box[0] == 0 or box[1] == 0 or box[2] == im.width or box[3] == im.height
    if not effect:
        im = im.crop(box)
    if rot:
        im = im.rotate(rot, expand=True, resample=Image.Resampling.BICUBIC)
    size = tuple(row["size"])
    w, h = size
    dim = row["kind"] == "dimensions"
    fill = row.get(
        "fill", 0.65 if dim or row.get("caption_key") else 0.9 if strict else 0.72
    )
    require(0.05 <= fill <= 1, "fill")
    scaled = ImageOps.contain(im, (round(w * fill), round(h * fill)), SAMPLE)
    center = row.get(
        "center",
        [
            0.4 if dim and row.get("axis") in ("height", "both") else 0.5,
            0.46 if dim else 0.56 if row.get("caption_key") else 0.5,
        ],
    )
    x, y = [
        round(c * whole - part / 2)
        for c, whole, part in zip(center, size, scaled.size, strict=True)
    ]
    if mixed:
        if row["kind"] == "main_scene":
            row.setdefault("product_box", [0.03, 0.05, 0.68, 0.95])
            row.setdefault("panel_box", [0.69, 0.63, 0.98, 0.97])
        else:
            row.setdefault("product_box", [0.65, 0.05, 0.97, 0.95])
            row.setdefault("panel_box", [0.02, 0.05, 0.62, 0.95])
    if effect:
        row.setdefault("product_box", [0.02, 0.02, 0.98, 0.98])
    if "product_box" in row:
        scaled, (x, y) = fit_region(im, row["product_box"], size)
    require(
        0 <= x <= w - scaled.width and 0 <= y <= h - scaled.height,
        "product outside frame",
    )
    layer = Image.new("RGBA", size)
    layer.paste(scaled, (x, y))
    if mixed:
        inset = picture(asset(root, s, row["panel_source"]))
        panel, at = fit_region(inset, row["panel_box"], size)
        require(panel.getchannel("A").getbbox(), "empty inset")
        area = (*at, at[0] + panel.width, at[1] + panel.height)
        require(
            not layer.crop(area).getchannel("A").getbbox(),
            "panel overlaps product; adjust boxes",
        )
        layer.paste(panel, at)
        row["panel_bounds"] = area
    mask = layer.getchannel("A")
    bounds = mask.getbbox()
    require(bounds, "empty subject")
    row.update(
        bounds=bounds,
        cutout=key,
        source_touches_edge=clipped,
        scale=scaled.width / im.width,
    )
    if row.get("background"):
        bg = ImageOps.fit(
            picture(asset(root, s, row["background"], "background")), size, SAMPLE
        )
        require(bg.getchannel("A").getextrema()[0] == 255, "background must be opaque")
        bg = bg.convert("RGB")
    else:
        bg = Image.new("RGB", size, row.get("color") or "white")
    if row.get("shadow"):
        require(row["shadow"] == "floor", "use floor shadow only on flat base")
        x0, _, x1, y1 = bounds
        shade = Image.new("L", size)
        rad = max(2, round(0.018 * min(w, h)))
        ImageDraw.Draw(shade).ellipse((x0, y1 - rad, x1, y1 + rad), fill=90)
        bg.paste((0, 0, 0), (0, 0, w, h), shade.filter(ImageFilter.GaussianBlur(rad)))
    if font:
        require(
            font.is_file() and font.suffix.lower() in (".ttf", ".ttc", ".otf"),
            "local licensed font only",
        )
        row["font_sha"] = sha(font)
    text = prompt(root, slot, s, row)
    version = slot + "-" + digest([s, row, text, "0.3"])[:16]
    folder = root / "source_files" / version
    folder.mkdir(exist_ok=True)
    target = root / "candidates" / (version + ".png")
    report = root / "reports" / (version + ".json")
    if report.exists():
        verify(root, version, allow_failed=True)
        return version
    layer.save(folder / "subject.png")
    mask.save(folder / "mask.png")
    protected = mask.point(lambda a: 255 if a == 255 else 0)
    protected.save(folder / "protected.png")
    ImageOps.invert(mask).save(folder / "edit.png")
    base = Image.composite(layer.convert("RGB"), bg, mask)
    base.save(folder / "base.png")
    svg, labels = annotate(base, row, s["facts"], font)
    (folder / "layout.svg").write_text(svg, encoding="utf8")
    base.save(target, icc_profile=SRGB)
    small = base.copy()
    small.thumbnail((320, 320))
    small.save(folder / "mobile.png")
    qc = check(target, folder, row)
    # Re-open the actual input, not the adjusted cutout or cached subject layer.
    original = picture(asset(root, s, row["source"]))
    native_alpha = original.getchannel("A")
    native = native_alpha.getextrema()[0] == 0 and not effect
    mask_changed = native and native_alpha.tobytes() != source_mask.tobytes()
    original.putalpha(source_mask)
    if not effect:
        original = original.crop(box)
    if rot:
        original = original.rotate(rot, expand=True, resample=Image.Resampling.BICUBIC)
    original = original.resize(scaled.size, SAMPLE)
    rect = (x, y, x + scaled.width, y + scaled.height)
    exact = bool(effect or (not row.get("ev") and not row.get("gains")))
    identity = assess(
        original, base.crop(rect), original.getchannel("A"), offset=(x, y), exact=exact
    )
    identity["exact"] = exact
    identity.update(
        source=row["source"],
        source_sha256=s["hashes"][row["source"]],
        source_role=row["source"].split("/")[0],
        native_alpha_changed=mask_changed,
        scope="whole_photo" if effect else "primary_subject",
        placement=rect,
    )
    if mask_changed:
        identity["flags"].append("source_alpha_changed")
        identity["status"] = "difference_review"
    if mixed:
        ref = picture(asset(root, s, row["panel_source"])).resize(panel.size, SAMPLE)
        inset_check = assess(
            ref, base.crop(area), ref.getchannel("A"), offset=at, exact=True
        )
        inset_check.update(
            source=row["panel_source"], source_sha256=s["hashes"][row["panel_source"]]
        )
        identity["inset"] = inset_check
        if inset_check["flags"]:
            identity["flags"].append("check_inset")
            identity["status"] = "difference_review"
    qc["identity"] = identity
    if (
        mixed or row["kind"] == "main_lifestyle"
    ) and cfg["market"].strip().lower().startswith("amazon"):
        qc["warning_main"] = (
            "This scene or mixed layout is a visual main-image candidate. It may not meet Amazon main-image rules."
        )
    qc.update(
        labels=labels,
        recipe=row,
        profile=digest(s),
        files={f.name: sha(f) for f in folder.iterdir() if f.is_file()},
    )
    save(folder / "snapshot.json", s)
    qc["files"]["snapshot.json"] = sha(folder / "snapshot.json")
    save(
        root / "reports" / (version + ".review.json"),
        read(HOME / "templates/review.json"),
    )
    save(report, qc)
    return version


def verify(root, v, *, allow_failed=False):
    import re

    require(
        re.fullmatch(r"(MAIN|PT\d\d|A-PLUS(-\d\d)?)-[0-9a-f]{16}", v), "invalid version"
    )
    report = read(root / "reports" / (v + ".json"))
    folder = root / "source_files" / v
    for name, h in report["files"].items():
        require(
            Path(name).name == name and sha(folder / name) == h,
            "layer changed; create another version",
        )
    target = root / "candidates" / (v + ".png")
    require(sha(target) == report["sha256"], "candidate changed")
    require(
        allow_failed
        or (
            not check(target, folder, report["recipe"])["errors"]
            and not report["errors"]
        ),
        "QC failed",
    )
    return report
