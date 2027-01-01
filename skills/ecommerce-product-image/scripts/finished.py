"""User-confirmed product appearances. No uploads, billing or photo assertions."""

import re
from pathlib import Path

from project import digest, picture, read, require, save, sha
from provider_setup import valid_origin
from recovery import candidate, optional
from selection import eligible


def existing(root, token, origin, native):
    entry = read(root / "logs/live.json")[token]
    path = candidate(root, token, entry)
    eligible(root, token, entry)
    require(entry["origin"] == origin, "reuse authorized on original relay only")
    if native:
        if entry["native_size"] != entry["size"]:
            path = path.with_suffix(".native.png")
        require(
            path.relative_to(root).as_posix() == entry["native_file"]
            and path.resolve() == root.resolve() / entry["native_file"]
            and path.stat().st_nlink == 1
            and sha(path) == entry.get("native_sha256"),
            "verify the full native frame before reuse",
        )
    return path


def check_file(root, path, checksum, *, importing=False):
    require(
        path.is_file() and not path.is_symlink() and sha(path) == checksum,
        "finished reference changed",
    )
    inventory = read(root / "analysis/asset_manifest.json")["files"]
    rights = read(root / "rights.json")
    for key, item in inventory.items():
        if item["sha256"] == checksum:
            require(
                not key.startswith("competitor_refs/")
                and not rights.get(key, {}).get("blocked"),
                "competitor or blocked asset cannot be a finished reference",
            )
            if key.startswith("supplier_photos/"):
                raise ValueError("use the supplier rights and evidence workflow")
    if not importing:
        return
    # Never re-import a rejected current-project output as an external file.
    for entry in optional(root, "logs/live.json").values():
        if checksum in (entry.get("sha256"), entry.get("native_sha256")):
            raise ValueError("use the existing candidate token for project images")


def register(root, ref, origin, native):
    if re.fullmatch("[a-f0-9]{64}", ref):
        path = existing(root, ref, origin, native)
        return {"token": ref, "native": native, "sha256": sha(path)}
    require(not native, "native flag requires candidate tokens")
    path = Path(ref).expanduser().resolve(strict=True)
    require(
        not path.is_relative_to(root.resolve()) and "competitor_refs" not in path.parts,
        "use an authorized external finished image or a project candidate token",
    )
    checksum = sha(path)
    check_file(root, path, checksum, importing=True)
    picture(path)
    from PIL import Image

    with Image.open(path) as image:
        suffix = {
            "JPEG": "jpg",
            "PNG": "png",
            "WEBP": "webp",
            "TIFF": "tif",
            "BMP": "bmp",
        }[image.format]
    from handoff import write_copy

    folder = root / "assets/finished"
    require(
        folder.resolve() == root.resolve() / "assets/finished",
        "invalid reference folder",
    )
    out = folder / (checksum + "." + suffix)
    require(not out.is_symlink(), "invalid reference path")
    write_copy(out, path.read_bytes())
    check_file(root, out, checksum)
    return {"sha256": checksum, "suffix": suffix}


def bootstrap(root):
    """Allow an empty project to start from approved files without fictitious facts."""
    a = root / "analysis"
    manifest = read(a / "asset_manifest.json")
    if manifest["files"] or (a / "image_plan.json").exists():
        return
    profile = read(a / "product_identity.json")
    profile.update(revision=manifest["revision"], finished_only=True)
    brief = read(a / "visual_brief.json")
    for key, value in {
        "audience": "Product shoppers",
        "camera": "Use only visible views",
        "lighting": "Follow the shot direction",
        "layout": "Keep the product clear",
    }.items():
        if not brief.get(key):
            brief[key] = value
    save(a / "product_identity.json", profile)
    save(a / "visual_brief.json", brief)


def bind(root, args):
    from aplus import module_plan
    from product import api_plan
    from project import plan
    from source_review import VISIBLE

    require(args.evidence.strip(), "record user confirmation of finished appearance")
    require(not args.outline or args.aplus is not None, "use outline with --aplus")
    require(1 <= len(args.ref) <= 3, "select one to three finished images")
    visible = [[] for _ in args.ref]
    for item in args.visible:
        index, sep, field = item.partition(".")
        if not sep:
            index, field = "1", item
        require(
            index in ("1", "2", "3")
            and int(index) <= len(visible)
            and field in VISIBLE,
            "identify an input and a visible appearance field",
        )
        visible[int(index) - 1].append(field)
    require(
        args.edit is None
        or (args.edit.strip() and len(args.kind or args.slots or []) == 1),
        "target one slot for an in-place edit",
    )
    require(
        args.tier == "premium" or args.aplus is not None,
        "choose an A+ tier only for A+ modules",
    )
    require(not args.outline or args.aplus is not None, "use outline with --aplus")
    valid_origin(args.upload_to)
    refs = [register(root, ref, args.upload_to, args.native) for ref in args.ref]
    keys = ["finished/" + item["sha256"] for item in refs]
    require(len(set(keys)) == len(keys), "choose distinct finished images")
    path = root / "analysis/image_plan.json"
    if args.slots:
        slots = args.slots
        rows = read(path)["shots"]
        used = {
            e["slot"].split("~")[0] for e in optional(root, "logs/live.json").values()
        }
        require(
            all(
                s in rows
                and s not in used
                and rows[s]["route"] in ("C", "D")
                and not rows[s].get("revision")
                for s in slots
            ),
            "bind only unsubmitted product slots",
        )
    else:
        bootstrap(root)
        if args.aplus is not None:
            slots = module_plan(root, args.aplus, args.tier, append=True, outline=args.outline)
        else:
            slots = plan(root, args.kind, append=True)
        api_plan(root, slots)
    design = read(path)
    save(path.with_name("previous-" + digest(design)[:16] + ".json"), design)
    binding = {
        "evidence": args.evidence.strip(),
        "refs": refs,
        "upload_to": args.upload_to,
        "style": not args.new_style,
        "visible": visible,
        "edit": args.edit,
    }
    for slot in slots:
        row = design["shots"][slot]
        row.update(
            finished=binding,
            source=keys[0],
            source_role="Approved edit base"
            if args.edit
            else "Approved product appearance",
            roles={k: "Complementary approved product view" for k in keys[1:]},
            use_product_pilot=False,
            use_style=False,
            ready=False,
        )
        if args.edit:
            row.update(
                scene="Keep the approved base scene except for the requested change.",
                layout="Preserve the approved image composition.",
                edit=args.edit,
            )
    save(path, design)
    return {"slots": slots, "references": keys, "submitted": False}


def resolve(root, state, row):
    """Recheck local copies, source decisions and ordered hashes at every preflight."""
    binding = row["finished"]
    refs = binding["refs"]
    require(
        binding["evidence"].strip()
        and 1 <= len(refs) <= 3
        and row["route"] in ("C", "D")
        and not row.get("use_product_pilot")
        and not row.get("use_style")
        and "asset" not in row.get("revision", {}),
        "invalid finished reference binding",
    )
    origin = binding["upload_to"]
    valid_origin(origin)
    paths = {}
    hashes = {}
    grants = {}
    sources = {}
    for ref, fields in zip(refs, binding["visible"], strict=True):
        checksum = ref["sha256"]
        require(re.fullmatch("[0-9a-f]{64}", checksum), "invalid reference hash")
        key = "finished/" + checksum
        if "token" in ref:
            path = existing(root, ref["token"], origin, ref["native"])
            require(sha(path) == checksum, "approved image changed")
        else:
            require(
                ref["suffix"] in ("png", "jpg", "webp", "tif", "bmp"),
                "invalid reference format",
            )
            relative = "assets/" + key + "." + ref["suffix"]
            path = root / relative
            require(
                path.resolve() == root.resolve() / relative
                and path.stat().st_nlink == 1,
                "invalid reference path",
            )
            check_file(root, path, checksum)
        paths[key] = path.relative_to(root).as_posix()
        hashes[key] = checksum
        grants[key] = {"sha256": checksum, "upload_to": origin}
        sources[key] = {
            "match": "exact",
            "use": "product",
            "trust": fields,
            "values": {},
        }
    require(
        list(paths) == [row["source"], *row["roles"]] and len(paths) == len(refs),
        "finished reference order changed",
    )
    require(
        not (
            set(state.get("disputes", {}))
            - {k for k, v in state.get("updates", {}).items() if v["source"] == "user"}
        ),
        "resolve outstanding product corrections",
    )
    return dict(
        state,
        finished_paths=paths,
        hashes={**state["hashes"], **hashes},
        rights={**state["rights"], **grants},
        sources=sources,
    )


def guidance(row):
    b = row["finished"]
    text = "Use the user-approved finished images as authoritative references for the visible product. Preserve its colors, scale, shape, construction, markings, pattern and orientation. Do not invent hidden views, specifications, accessories or claims."
    if not row.get("revision"):
        if b["edit"]:
            text += (
                " Edit image 1 in place. Keep everything else unchanged. Only change the following. "
                + b["edit"]
            )
        else:
            text += " Compose for the requested placement. Do not copy overlays, promotional text, unrelated props or borders."
        if b["style"]:
            text += " Match the first image's photographic style and lighting where compatible with the new shot."
    return text
