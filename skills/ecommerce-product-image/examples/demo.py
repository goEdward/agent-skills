"""Generate an original synthetic fixture and local previews, never an approval."""

import sys
from pathlib import Path

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from project import init, plan, read, save, scan
from studio import render


def fixture(root):
    if root.exists():
        raise FileExistsError(root)
    init(root)
    path = root / "input/self_photos/front.png"
    im = Image.new("RGBA", (1350, 1100))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((115, 160, 1235, 930), 138, fill="#0F363D")
    d.rounded_rectangle((115, 148, 1235, 892), 138, fill="#226067")
    d.rounded_rectangle((142, 175, 1208, 865), 116, outline="#97CFC2", width=7)
    d.rounded_rectangle((414, 248, 936, 345), 49, fill=(0, 0, 0, 0))
    d.arc((396, 229, 954, 364), 0, 180, fill="#77ABA5", width=6)
    for x in range(265, 1090, 82):
        d.rounded_rectangle((x, 478, x + 10, 776), 5, fill="#13444D")
        d.rounded_rectangle((x + 10, 480, x + 15, 774), 3, fill="#69A89F")
    im.save(path)
    info = read(root / "input/product_info.json")
    info["confirmed"] = {"width": "28 cm", "features": "Integrated grip"}
    save(root / "input/product_info.json", info)
    scan(root)
    a = root / "analysis"
    m = read(a / "asset_manifest.json")
    p = read(a / "product_identity.json")
    p.update(revision=m["revision"], reviewed=list(m["files"]))
    p["observations"] = {
        "self_photos/front.png": {
            "sha256": m["files"]["self_photos/front.png"]["sha256"],
            "original_checked": True,
            "notes": "Synthetic teal front, one opening, raised strips below",
        }
    }
    for k, v in info["confirmed"].items():
        p["facts"][k] = {"source": "user", "value": v}
    for k, v in {
        "shape": "rounded rectangular panel",
        "color": "teal",
        "openings": "one horizontal slot",
        "angles": "front",
    }.items():
        p["facts"][k] = {
            "source": "photo",
            "asset": "self_photos/front.png",
            "value": v,
        }
    save(a / "product_identity.json", p)
    save(
        a / "visual_brief.json",
        {
            "audience": "home organizers",
            "lighting": "soft frontal",
            "camera": "eye level",
            "layout": "centered, clear edges",
            "assumptions": ["Synthetic exercise only"],
        },
    )
    plan(root, ["main", "dimensions", "feature"])
    file = a / "image_plan.json"
    data = read(file)
    for row in data["shots"].values():
        row.update(ready=True)
    data["shots"]["PT01"].update(orthogonal=True, axis="width", caption_key=None)
    data["shots"]["PT02"].update(color="#F1E9DD", caption_key="features")
    save(file, data)
    return [render(root, slot) for slot in data["shots"]]


if __name__ == "__main__":
    print(fixture(Path(sys.argv[1]).resolve()))
