"""Read only explicitly supplied images before creating a production project."""

from pathlib import Path

from project import KINDS, digest, read, require, save, sha
from recovery import MAX_BATCH, optional, preview

EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".tiff", ".tif", ".bmp"}


def peek(root, args):
    require(args.kind in KINDS[:3] and args.offset >= 0, "invalid source or offset")
    require(not (root / "state.json").exists(), "use preview for a registered project")
    require(
        all(p.name in ("input", ".intake", ".studio.lock") for p in root.iterdir()),
        "choose an empty private project directory",
    )
    paths = []
    for name in args.keys:
        path = Path(name).expanduser()
        require(not path.is_symlink(), "use an explicit regular file or directory")
        if path.is_dir():
            paths.extend(
                p
                for p in sorted(path.iterdir())
                if not p.name.startswith(".")
                and p.suffix.lower() in EXTENSIONS
                and p.is_file()
            )
        else:
            paths.append(path)
    stage = root / ".intake"
    # Pagination should not hash a whole directory again for every two files.
    # Only an index hint: preview independently verifies every selected file.
    index = optional(stage, "files.json") if args.offset else {}
    unique = {}
    for file in dict.fromkeys(paths):
        require(
            file.is_file()
            and not file.is_symlink()
            and file.stat().st_nlink == 1
            and file.suffix.lower() in EXTENSIONS
            and file.stat().st_size <= 150_000_000,
            "use regular supported photos only",
        )
        stat = file.stat()
        stamp = digest(
            [
                str(file.resolve()),
                stat.st_size,
                stat.st_mtime_ns,
                stat.st_ctime_ns,
                stat.st_ino,
            ]
        )
        if stamp not in index:
            index[stamp] = sha(file)
        unique.setdefault(args.kind + "/" + index[stamp], file)
    require(args.offset < len(unique), "no images at this offset")
    count = 1 if args.crop or args.native else MAX_BATCH
    keys = list(unique)[args.offset : args.offset + count]
    result = preview(
        stage,
        keys,
        args.crop,
        args.repeat,
        args.detail,
        args.native,
        args.texture,
        external=unique,
    )
    issued = optional(stage, "issued.json")
    for row in result["previews"]:
        if not row.get("blocked"):
            issued[row["input"]] = True
        if "file" in row:
            row["file"] = ".intake/" + row["file"]
    save(stage / "issued.json", issued)
    save(stage / "files.json", index)
    end = args.offset + len(keys)
    return dict(
        result, distinct=len(unique), next_offset=end if end < len(unique) else None
    )


def inherit(root, files):
    from image_notes import PATH

    source = root / ".intake" / PATH
    if not source.is_file():
        return 0
    notes = optional(root, PATH) or {"version": 1, "images": []}
    seen = {(r["source"].get("key"), r["sha256"]) for r in notes["images"]}
    staged = {r["source"]["key"]: r for r in read(source)["images"]}
    count = 0
    for key, item in files.items():
        fingerprint = item["sha256"]
        row = staged.get(key.split("/")[0] + "/" + fingerprint)
        if (
            not row
            or row["sha256"] != fingerprint
            or "error" in item
            or (key, fingerprint) in seen
        ):
            continue
        notes["images"].append(dict(row, source={"type": "asset", "key": key}))
        count += 1
    if count:
        save(root / PATH, notes)
    return count
