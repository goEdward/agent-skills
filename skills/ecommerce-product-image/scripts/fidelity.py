"""Read-only triage for two observations of the same view. Never grants approval."""

import cv2
import numpy as np
from PIL import Image
from project import picture, require, sha


def _mask(im, path):
    if path:
        mask = picture(path)
        r, g, b, a = mask.split()
        require(
            mask.size == im.size
            and a.getextrema() == (255, 255)
            and r.tobytes() == g.tobytes() == b.tobytes(),
            "mask must be opaque grayscale at oriented image size",
        )
        return r
    alpha = im.getchannel("A")
    return alpha if alpha.getextrema()[0] < 255 else None


def _regions(binary, offset, minimum=9):
    if not binary.any():
        return []
    n, _, stats, _ = cv2.connectedComponentsWithStats(binary.astype("uint8"))
    dx, dy = offset
    return [
        [dx + x, dy + y, dx + x + w, dy + y + h]
        for x, y, w, h, size in sorted(stats[1:n].tolist(), key=lambda a: -a[4])[:5]
        if size >= minimum
    ]


def assess(ref, target, mask, target_mask=None, offset=(0, 0), exact=False):
    """Images have already been placed in the same coordinate system."""
    require(ref.size == target.size == mask.size, "align image and mask first")
    a = np.asarray(mask)
    flags = []
    report = {
        "status": "visual_review",
        "flags": flags,
        "approved": False,
        "independent_outline": target_mask is not None,
    }
    core = a == 255
    if target_mask is not None:
        require(target_mask.size == mask.size, "candidate mask size")
        b = np.asarray(target_mask)
        core &= b == 255
        missing, extra = (a >= 128) & (b < 128), (b >= 128) & (a < 128)
        changed = missing | extra
        count = int(((a >= 128) | (b >= 128)).sum())
        report.update(
            outline_delta=round(float(changed.sum()) / max(1, count), 6),
            missing_pixels=int(missing.sum()),
            extra_pixels=int(extra.sum()),
            outline_boxes=_regions(changed, offset),
        )
        if report["outline_delta"] >= 0.01 or report["outline_boxes"]:
            flags.append("outline")
    core = cv2.erode(core.astype("uint8"), np.ones((5, 5), np.uint8)) > 0
    report["sampled_pixels"] = int(core.sum())
    if report["sampled_pixels"] < 64:
        flags.append("insufficient_opaque_area")
        report["status"] = "inconclusive"
        return report
    u, v = np.asarray(ref.convert("RGB")), np.asarray(target.convert("RGB"))
    raw = cv2.absdiff(u, v).max(axis=2)
    report["nonidentical_pixels"] = int(((raw > 0) & core).sum())
    if exact:
        max_delta = raw
    else:
        # Ignore fine resampling and chroma noise while retaining coherent patches.
        delta = cv2.absdiff(
            cv2.GaussianBlur(u, (5, 5), 1.1), cv2.GaussianBlur(v, (5, 5), 1.1)
        )
        max_delta = delta.max(axis=2)
    changed = (max_delta >= (1 if exact else 28)) & core
    report.update(
        median_channel_delta=float(np.median(max_delta[core])),
        changed_fraction=round(float(changed.sum()) / report["sampled_pixels"], 6),
        difference_boxes=_regions(changed, offset, 1 if exact else 9),
    )
    if exact and report["nonidentical_pixels"]:
        flags.append("exact_difference")
    if report["median_channel_delta"] >= 10:
        flags.append("tone_or_color")
    if report["difference_boxes"] or report["changed_fraction"] >= 0.01:
        flags.append("local_difference")
    if flags:
        report["status"] = "difference_review"
    return report


def compare(
    reference, candidate, mask=None, candidate_mask=None, same_view=False, exact=False
):
    """Exact framing with one mask, or fit by two independently supplied silhouettes."""
    a, b = picture(reference), picture(candidate)
    ma, mb = _mask(a, mask), _mask(b, candidate_mask)
    result = {
        "exact": exact,
        "reference": sha(reference),
        "candidate": sha(candidate),
        "status": "inconclusive",
        "approved": False,
        "flags": [],
    }
    for key, path in (("reference_mask", mask), ("candidate_mask", candidate_mask)):
        if path:
            result[key] = sha(path)
    if not same_view or ma is None:
        result["flags"] = [
            "confirm_same_view" if not same_view else "reference_mask_required"
        ]
        return result
    require(ma.getbbox(), "empty reference mask")
    if mb is None:
        if a.size != b.size:
            result["flags"] = ["candidate_mask_required"]
            return result
        result["alignment"] = "fixed_frame"
    else:
        require(mb.getbbox(), "empty candidate mask")

        def bounds(m):
            return m.point(lambda v: 255 if v >= 128 else 0).getbbox()

        src, dst = bounds(ma), bounds(mb)
        if not src or not dst:
            result["flags"] = ["insufficient_opaque_area"]
            return result
        w, h = src[2] - src[0], src[3] - src[1]
        dw, dh = dst[2] - dst[0], dst[3] - dst[1]
        ratio = (dw / dh) / (w / h)
        result["aspect_ratio_change"] = round(ratio - 1, 5)
        scale = max(dw, dh) / max(w, h)
        rw, rh = max(1, round(w * scale)), max(1, round(h * scale))
        at = (round((dst[0] + dst[2] - rw) / 2), round((dst[1] + dst[3] - rh) / 2))
        if at[0] < 0 or at[1] < 0 or at[0] + rw > b.width or at[1] + rh > b.height:
            result["flags"] = ["clipped_or_incompatible_shape"]
            if abs(ratio - 1) > 0.02:
                result.update(
                    status="difference_review",
                    flags=["aspect_ratio", "clipped_or_incompatible_shape"],
                )
            return result
        # Never stretch one axis to make a distorted item appear to fit.
        a.putalpha(ma)
        projected = Image.new("RGBA", b.size)
        projected.paste(a.crop(src).resize((rw, rh), Image.Resampling.LANCZOS), at)
        a, ma = projected, projected.getchannel("A")
        result.update(alignment="silhouette_uniform", scale=scale)
    result.update(assess(a, b, ma, mb, exact=exact))
    if abs(result.get("aspect_ratio_change", 0)) > 0.02:
        result["flags"].append("aspect_ratio")
        result["status"] = "difference_review"
    return result
