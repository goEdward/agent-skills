"""Validate existing mask grants. Never derive a mask or alter product pixels."""

import base64
import io
import json
import re

from PIL import Image, ImageChops
from project import require, sha

HARD_MODEL = "gemini-nano-banana-3"


def mask_path(root, filename):
    path = root / "assets/masks" / filename
    require(
        re.fullmatch(r"[a-zA-Z0-9_-]+\.png", filename)
        and path.resolve() == root.resolve() / "assets/masks" / filename
        and path.is_file()
        and path.stat().st_nlink == 1,
        "invalid edit mask path",
    )
    return path


def encode_mask(root, grant, target, first, name, spec):
    caps = spec.get("capabilities", {})
    mode = grant.get("mode", "gpt_alpha")
    hard = mode == "gemini_hard"
    require(
        target
        and (
            (
                hard
                and name == "gemini"
                and spec["model"] == HARD_MODEL
                and caps.get("hard_mask_edit") is True
            )
            or (
                mode == "gpt_alpha"
                and name == "gpt_image"
                and caps.get("mask_edit") is True
            )
        ),
        "mask requires explicit compatible relay and model support",
    )
    path = mask_path(root, grant["file"])
    require(
        grant["sha256"] == sha(path)
        and grant["target_sha256"] == target["sha256"]
        and grant["upload_to"] == spec["base_url"],
        "invalid edit mask or permission",
    )
    with (
        Image.open(path, formats=["PNG"]) as region,
        Image.open(io.BytesIO(base64.b64decode(first["inlineData"]["data"]))) as source,
    ):
        require(
            region.size == source.size
            and region.n_frames == 1
            and region.getexif().get(274, 1) == 1,
            "use a single upright PNG matching image one",
        )
        if hard:
            w, h = source.size
            require(
                min(w, h) >= 512 and w * h <= 2048**2 and max(w, h) <= 8 * min(w, h),
                "check Gemini hard mask resolution and aspect ratio",
            )
            colors = region.convert("RGBA").getcolors(2)
            require(
                region.mode in ("1", "L", "RGB", "RGBA", "P")
                and colors
                and {c for _, c in colors} == {(0, 0, 0, 255), (255, 255, 255, 255)},
                "use opaque binary PNG, black protected and white editable",
            )
            clean = region.convert("L")
            clean.info.clear()
        else:
            require(
                region.mode == "RGBA"
                and region.getchannel("A").getextrema() == (0, 255),
                "mask must match image one and include clear and opaque pixels",
            )
            clean = Image.new("RGBA", region.size, "white")
            clean.putalpha(region.getchannel("A"))
        buf = io.BytesIO()
        clean.save(buf, "PNG")
        return buf.getvalue()


def gemini_parts(images, mask):
    # Append the mask last so the numbered photographic references stay stable.
    return [
        dict(images[0], imageMetadata={"referenceType": "BASE_IMAGE"}),
        *images[1:],
        {
            "inlineData": {
                "mimeType": "image/png",
                "data": base64.b64encode(mask).decode(),
            },
            "imageMetadata": {"referenceType": "MASK"},
        },
    ]


def protected_pixels_match(body, result):
    """Compare the actual submitted base and mask to the native response before resize."""
    parts = json.loads(body)["contents"][0]["parts"]

    def pixels(part, mode):
        with Image.open(io.BytesIO(base64.b64decode(part["inlineData"]["data"]))) as im:
            return im.convert(mode)

    source = pixels(parts[1], "RGBA")
    if result.size != source.size:
        return False
    protected = ImageChops.invert(pixels(parts[-1], "L"))
    diff = ImageChops.difference(source, result)
    return all(
        ImageChops.multiply(band, protected).getbbox() is None for band in diff.split()
    )
