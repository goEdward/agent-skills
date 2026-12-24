"""Prepare scoped Notion edits offline. Never holds credentials or calls Notion."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tempfile
from uuid import UUID

CACHE = Path.home() / ".config" / "agent-secrets" / "bookmarks-to-notion" / "st-checks"
LABELS = {
    "title": r"标题|title",
    "highlights": r"亮点|商品亮点|item highlights?",
    "bullets": r"五点|五点描述|bullet points?|bullets",
    "description": r"描述|产品描述|description",
    "description_code": r"描述代码|description code",
    "st": r"ST|Search Terms",
}
SCOPES = {
    "full_listing": ("title", "highlights", "bullets", "description"),
    "title_highlights": ("title", "highlights"),
    "st": ("st",),
}
BLOCK = re.compile(r'(?m)^(<toggle(?: heading="h[1-4]")?>)\n([^\n]+)\n((?s:.*?))^</toggle>[ \t]*$')
FENCE = re.compile(r"\x60{3}(?:txt|text|plain text)?\n(.*?)\n?\x60{3}", re.S | re.I)


def require(ok, why):
    if not ok:
        raise ValueError(why)


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def plain(body, key):
    raw = body.strip("\n")
    if raw in ("", "<p />"):
        return [] if key == "bullets" else ""
    fence = FENCE.fullmatch(raw)
    if fence:
        raw = fence[1]
        require("\x60\x60\x60" not in raw, "多个代码块，先选版本")
    else:
        require(not re.search(r"(?m)^\s*(?:#|>)|<[/a-zA-Z]|\]\(|\*\*|__|\x60|\\\n", raw),
                f"{key} 含格式或复杂内容，先核对原文")
    if not fence:
        require(not re.search(r"~~|(?<!\w)(?:\*[^*\n]+\*|_[^_\n]+_)(?!\w)", raw),
                f"{key} 含删除线或斜体，先核对原文")
    if key == "bullets":
        lines = [line for line in raw.splitlines() if line.strip()]
        if not fence:
            if all(re.match(r"^[-*•]\s+", line) for line in lines):
                lines = [re.sub(r"^[-*•]\s+", "", line) for line in lines]
            elif all(re.match(fr"^{i}[.)、]\s+", line) for i, line in enumerate(lines, 1)):
                lines = [re.sub(r"^\d+[.)、]\s+", "", line) for line in lines]
        return lines
    if key in ("title", "highlights", "st"):
        require("\n" not in raw, f"{key} 有多行或多个候选，先选定")
    return raw


def parse(text):
    # Find the section in a same-length mask. Preserve the original toggle bodies.
    masked = re.sub(r"(?ms)^\x60{3}[^\n]*\n.*?^\x60{3}[ \t]*$",
                    lambda m: " " * len(m[0]), text)
    headings = list(re.finditer(r"(?im)^#[ \t]+Listing[ \t]*[:：]?[ \t]*$", masked))
    require(len(headings) == 1, "需唯一 Listing 区，多个版本请先指定")
    start = headings[0].end()
    boundary = re.search(r"(?m)^# ", masked[start:])
    section = text[start:start + boundary.start() if boundary else None]
    blocks = list(BLOCK.finditer(section))
    require(blocks and len(blocks) == section.count("<toggle") == section.count("</toggle>"),
            "折叠栏不完整、嵌套或样式不支持，先核对")
    found, fields, errors = {}, {}, {}
    for block in blocks:
        label = block[2].strip()
        require(not (re.search("标题|title", label, re.I) and
                     re.search("亮点|highlight", label, re.I)), "标题和亮点需分开核对")
        name = re.sub(r"\s*(?:[-－–—:： ]*\d+\s*(?:个)?(?:字符|字节|bytes?)|[（(]\s*(?:限制|max)?\s*\d+\s*(?:字符|字节|bytes?)?\s*[）)])$", "", label, flags=re.I)
        key = next((k for k, pattern in LABELS.items() if re.fullmatch(pattern, name, re.I)), None)
        if not key:
            require(not re.search("标题|亮点|五点|title|highlight|bullet|search terms|^ST|描述|description", label, re.I),
                    "存在合并栏或未知版本，先核对栏目")
            continue
        require(key not in found, f"{key} 有多个候选，先选定")
        found[key] = block
        try:
            fields[key] = plain(block[3], key)
        except ValueError as exc:
            errors[key] = str(exc)
    require(found, "未找到可识别的 Listing 栏")
    return found, fields, errors


def source_sku(data):
    """Bind only a fresh page property, never the caller's output row key."""
    candidates = []
    header, sep, _ = data["content"].partition("<content>")
    sources = [data.get("properties", {})]
    if sep:
        properties = re.findall(r"(?s)<properties>\s*(.*?)\s*</properties>", header)
        require(len(properties) <= 1, "页面属性重复")
        if properties and "赛狐" in properties[0]:
            sources.append(json.loads(properties[0]))
    for props in sources:
        require(isinstance(props, dict), "需提供完整页面属性对象")
        for key, value in props.items():
            if re.fullmatch(r"赛狐\s*SKU", key.strip(), re.I) and value is not None and value != "":
                require(isinstance(value, str) and value.strip(), "赛狐 SKU 需为非空文本")
                candidates.append(value.strip())
    require(len(set(candidates)) <= 1, "赛狐 SKU 不一致，重新读取核实")
    return candidates[0] if candidates else None


def card(data):
    page = UUID(data["page_id"]).hex
    site = data["site"]
    variant = data.get("variant", "")
    require(isinstance(variant, str) and re.fullmatch("[A-Z]{2}", site), "需明确站点和变体")
    text = data["content"].replace("\r\n", "\n")
    require(not data.get("truncated"), "正文不完整")
    if "<content>" in text:
        header, _, rest = text.partition("<content>")
        require("</content>" in rest, "缺少正文结尾")
        url = re.search(r'<page url="([^"]+)"', header)
        if url:
            require(url[1].split("?")[0].replace("-", "").lower().endswith(page), "页面 ID 不一致")
        text = rest.split("</content>", 1)[0]
    blocks, fields, errors = parse(text)
    identity = digest([page, site, variant])
    return text, blocks, fields, errors, identity


def stamps(identity, fields):
    return {key: digest([identity, fields.get(key)]) for key in ("title", "bullets", "st")}


def state(identity, fields, errors, cache):
    if errors.keys() & {"title", "bullets", "st"}:
        return "unverified"
    if not fields.get("st"):
        return "missing"
    path = cache / (identity + ".json")
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "unverified"
    current = stamps(identity, fields)
    if not isinstance(saved, dict) or saved.keys() != current.keys():
        return "unverified"
    if any(saved[k] != current[k] for k in ("title", "bullets")):
        return "source_changed"
    return "current" if saved["st"] == current["st"] else "st_edited"


def render(key, value, previous):
    if key == "bullets":
        require(isinstance(value, list) and len(value) == 5 and
                all(isinstance(x, str) and x.strip() and "\n" not in x for x in value), "需要五条原文")
        value = "\n\n".join(value)
    require(isinstance(value, str) and value.strip() and "\r" not in value,
            f"{key} 不能为空")
    require(not re.search(r"</?(?:toggle|content|page|database)\b|\x60{3}|^# ", value, re.I | re.M),
            "内容与区块标记冲突，先人工核对")
    if (key == "description" or FENCE.fullmatch(previous.strip("\n")) or
            re.search(r"(?m)^(?:[-*+] |\d+[.)] |>)|[<>*_\x60\[\]\\]|~~|&(?:amp|lt|gt);", value)):
        return "\x60\x60\x60txt\n" + value + "\n\x60\x60\x60"
    return value


def save_st(cache, identity, fields):
    cache.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=cache, delete=False) as out:
        json.dump(stamps(identity, fields), out)
    try:
        os.replace(out.name, cache / (identity + ".json"))
    finally:
        Path(out.name).unlink(missing_ok=True)


def run(action, data, cache=CACHE):
    text, blocks, fields, errors, identity = card(data)
    seller_sku = source_sku(data)
    snapshot = digest([identity, seller_sku, {k: b[0] for k, b in blocks.items()}])
    if action == "inspect":
        return {"page_id": UUID(data["page_id"]).hex, "site": data["site"],
                "variant": data.get("variant", ""), "seller_sku": seller_sku,
                "snapshot": snapshot, "fields": fields, "issues": errors,
                "st_status": state(identity, fields, errors, cache)}
    scope = data["scope"]
    keys = SCOPES[scope]
    if scope == "st":
        require(fields.get("title") and len(fields.get("bullets", [])) == 5,
                "ST 需要明确标题及五点，缺项或多个版本请先核对")
    if scope != "st":
        require(data["site"] in ("US", "DE"), "文案仅支持 US 或 DE")
    if action == "verify":
        require(data["receipt"] == digest([identity, scope, fields, errors]), "回读与计划不一致，禁止自动重写")
        if scope == "st":
            require(fields.get("st"), "没有 ST")
            save_st(cache, identity, fields)
        return {"verified": True, "scope": scope}
    require(action == "plan" and data["snapshot"] == snapshot, "卡片、站点、变体或文案已变化，重新核对")
    draft = data["draft"]
    require(isinstance(draft, dict), "需提供已确认文案")
    if scope == "st":
        st, fit = draft.get("st"), data.get("fit")
        require(isinstance(st, str) and isinstance(fit, dict), "需提供 ST 与字节核验结果")
        count = len(st.replace(" ", "").encode("utf-8"))
        require(fit.get("search_terms") == st and 0 < count < 250 and
                type(fit.get("amazon_counted_bytes")) is int and count == fit["amazon_counted_bytes"]
                and type(fit.get("limit_exclusive")) is int and count < fit["limit_exclusive"] <= 250,
                "ST 须与实际 UTF-8 字节数一致且低于平台上限")
    require(set(draft) == set(keys), "字段与授权范围不符")
    require(not errors.keys() & set(keys), "目标栏有复杂内容，不自动覆盖")
    missing = set(keys) - blocks.keys()
    add_highlights = missing == {"highlights"} and data.get("add_highlights") is True
    require(not missing or add_highlights, "缺少独立栏，先确认补栏或提供原文")
    updates = []
    for key in keys:
        if key not in blocks:
            continue
        block = blocks[key]
        old = block[0]
        require(text.count(old) == 1, "同名区块不唯一")
        new = old
        body = render(key, draft[key], block[3])
        if fields.get(key) != draft[key]:
            new = f"{block[1]}\n{block[2]}\n\n{body}\n</toggle>"
        if key == "title" and add_highlights:
            body = render("highlights", draft["highlights"], "")
            new += f'\n\n<toggle heading="h2">\n亮点-125字符\n\n{body}\n</toggle>'
        if old != new:
            updates.append({"old_str": old, "new_str": new})
            text = text.replace(old, new, 1)
    _, after, issues = parse(text)
    require(after == {**fields, **draft} and issues == errors, "模拟写入改变原文或其他栏目")
    return {"content_updates": updates, "receipt": digest([identity, scope, after, issues])}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["inspect", "plan", "verify"])
    args = parser.parse_args()
    try:
        request = json.loads(sys.stdin.buffer.read().decode("utf-8-sig"))
        result = run(args.action, request)
        sys.stdout.buffer.write(json.dumps(result, ensure_ascii=False).encode("utf-8"))
    except (KeyError, TypeError, ValueError, OSError) as exc:
        sys.exit(f"停止处理卡片：{exc}")
