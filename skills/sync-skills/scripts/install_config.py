"""Local configuration backups and conservative Codex feature editing."""
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile

try:
    import tomllib
except ImportError:
    tomllib = None

KEY = "omit_skill_descriptions"


def backup(path):
    """Keep private snapshots outside both the checkout and the scanned rules directory."""
    if not path.is_file():
        return None
    data = path.read_bytes()
    folder = path.parent / ".agent-skills-backups"
    folder.mkdir(mode=0o700, exist_ok=True)
    dest = folder / (path.name + "." + hashlib.sha256(data).hexdigest() + ".bak")
    if not dest.exists():
        with os.fdopen(os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as stream:
            stream.write(data)
    if dest.read_bytes() != data:
        raise ValueError("Backup verification failed")
    return dest


def unchanged(path, expected):
    if path.is_symlink() or (path.read_bytes() if path.exists() else None) != expected:
        raise ValueError("Configuration changed during update. Retry after reviewing changes.")


def atomic(path, data, *, expected=...):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        tmp = Path(stream.name)
        stream.write(data)
    try:
        if expected is not ...:
            unchanged(path, expected)
        if expected is None:
            os.link(tmp, path)
        else:
            os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def descriptions(home, action="check", dry=False):
    path = home / "config.toml"
    state = home / ".agent-skills-backups" / "descriptions.json"
    if path.is_symlink() or (path.exists() and not path.is_file()):
        return "manual-review"
    try:
        baseline = path.read_bytes() if path.exists() else None
        raw = baseline or b""
        if state.is_symlink():
            return "manual-review"
        previous = state.read_bytes() if state.exists() else None
        record = json.loads(previous) if previous is not None else None
        if previous is not None and (
                not isinstance(record, dict) or "before" not in record
                or not re.fullmatch("[0-9a-f]{64}", str(record.get("after")))
                or (record["before"] is not None and not re.fullmatch("[0-9a-f]{64}", str(record["before"])))
                or not isinstance(record["after"], str)
                or not isinstance(record["before"], (str, type(None)))):
            return "manual-review"
    except (ValueError, OSError):
        return "manual-review"
    digest = hashlib.sha256(raw).hexdigest()
    if record and digest != record["after"] and record["before"] == (digest if baseline is not None else None):
        # A stopped install wrote the journal but not the config, or restore finished first.
        if action in {"restore", "apply"} and not dry:
            unchanged(state, previous)
            state.unlink()
            previous = None
        record = None
    if action == "restore":
        if not record:
            return "unmanaged"
        if digest != record["after"]:
            return "changed-since-install"
        if not dry:
            backup(path)
            if record["before"] is None:
                unchanged(path, baseline)
                path.unlink()
            else:
                before = record["before"]
                if not re.fullmatch("[0-9a-f]{64}", before):
                    raise ValueError("Invalid backup identifier")
                original = (state.parent / ("config.toml." + before + ".bak")).read_bytes()
                if hashlib.sha256(original).hexdigest() != before:
                    raise ValueError("Invalid configuration backup")
                atomic(path, original, expected=baseline)
            unchanged(state, previous)
            state.unlink()
        return "would-restore" if dry else "restored"
    if tomllib is None:
        return "requires-python-3.11"
    try:
        source = raw.decode("utf-8")
        parsed = tomllib.loads(source)
        features = parsed.get("features", {})
        if not isinstance(features, dict):
            return "manual-review"
        value = features.get(KEY)
        if value is False:
            return "included"
        if value is not None and value is not True:
            return "manual-review"
        if action == "check":
            return "omitted" if value else "default"
        if record and record["after"] != digest:
            return "changed-since-install"
        nl = "\r\n" if "\r\n" in source else "\n"
        header = re.search(r"(?m)^[ \t]*\[features\][ \t]*(?:#[^\r\n]*)?\r?$", source)
        if value is True:
            if not header:
                return "manual-review"
            tail = source[header.end():]
            end = re.search(r"(?m)^[ \t]*\[", tail)
            stop = end.start() if end else len(tail)
            section, count = re.subn(r"(?m)^([ \t]*omit_skill_descriptions[ \t]*=[ \t]*)true\b",
                                     r"\g<1>false", tail[:stop])
            if count != 1:
                return "manual-review"
            updated = source[:header.end()] + section + tail[stop:]
        elif header:
            pos = header.end() - int(source[header.end()-1] == "\r")
            updated = source[:pos] + nl + KEY + " = false" + source[pos:]
        else:
            updated = source + (nl if source else "") + "[features]" + nl + KEY + " = false" + nl
        parsed.setdefault("features", {})[KEY] = False
        if tomllib.loads(updated) != parsed:
            return "manual-review"
    except ValueError:
        return "manual-review"
    if dry:
        return "would-include"
    data = updated.encode("utf-8")
    state.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = {"before": digest if backup(path) else None, "after": hashlib.sha256(data).hexdigest()}
    unchanged(path, baseline)
    journal = json.dumps(info).encode()
    atomic(state, journal, expected=previous)
    try:
        atomic(path, data, expected=baseline)
    except BaseException:
        unchanged(state, journal)
        if previous is None:
            state.unlink()
        else:
            atomic(state, previous, expected=journal)
        raise
    return "updated"


def invocation(entry: Path, home: Path) -> str:
    """Check the simple policy format used here. Never rewrite invocation preferences."""
    policy = entry / "agents" / "openai.yaml"
    if tomllib and (home / "config.toml").is_file():
        try:
            with (home / "config.toml").open("rb") as stream:
                config = tomllib.load(stream)
            for row in config.get("skills", {}).get("config", []):
                if row.get("enabled") is False and row.get("path"):
                    disabled = Path(row["path"]).expanduser().resolve()
                    if disabled in (entry.resolve(), (entry / "SKILL.md").resolve()):
                        return "disabled"
        except (ValueError, OSError, TypeError, AttributeError, RuntimeError):
            return "manual-review"
    if policy.is_file():
        text = policy.read_text(encoding="utf-8")
        match = re.search(r"(?m)^[ \t]+allow_implicit_invocation:\s*(true|false)\s*(?:#.*)?$", text)
        if match:
            return "explicit" if match[1] == "false" else "implicit-allowed"
        if "allow_implicit_invocation" in text:
            return "manual-review"
    return "default"
