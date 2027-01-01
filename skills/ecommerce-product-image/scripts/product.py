"""Single CLI for a private SKU workspace."""

import argparse
import json
import os
import time
from contextlib import contextmanager
from pathlib import Path

import cv2
from aplus import module_plan, proof
from collection_review import board
from fidelity import compare
from project import HOME, digest, init, job, plan, prompt, read, require, save, scan
from providers.live import (
    SELECTORS,
    acknowledge,
    choose,
    reserve_switch,
    series,
)
from providers.task import demand_grant, set_on_demand, usage
from references_inbox import cache_status, ingest, links
from studio import check, render
from workflow import best, export, repair, review_version, simulate


@contextmanager
def locked(root):
    require(not root.is_symlink(), "no project symlink")
    root = root.resolve()
    require(
        not root.is_relative_to(HOME) and not HOME.is_relative_to(root),
        "use a separate private project directory",
    )
    repo = HOME.parent.parent
    require(
        not (
            (repo / ".git").exists()
            and root.is_relative_to(repo)
            and HOME.parent.name == "skills"
        ),
        "keep products outside the skill repository",
    )
    root.mkdir(parents=True, exist_ok=True)
    lock = root / ".studio.lock"
    try:
        with lock.open("x") as f:
            f.write(str(os.getpid()))
    except FileExistsError:
        raise ValueError("project busy; check PID before removing stale lock")
    try:
        for folder, subs, files in os.walk(root):
            for name in subs + files:
                path = Path(folder) / name
                require(
                    not path.is_symlink()
                    and path.resolve() == path
                    and (path.is_dir() or path.stat().st_nlink == 1),
                    "no links in SKU",
                )
        yield root
    finally:
        lock.unlink(missing_ok=True)


def api_plan(root, slots):
    path = root / "analysis/image_plan.json"
    plan_data = read(path)
    for slot in slots:
        row = plan_data["shots"][slot]
        if row["kind"] in ("main_scene", "main_effect", "effect"):
            continue  # Evidence-only legacy formats cannot be synthesized.
        row.update(
            route="C",
            use_style=False,
            use_product_pilot="finished" not in row,
            priority="standard",
            edit="Preserve the product shown in the verified references.",
        )
        if row["kind"] in ("main", "white"):
            row["isolated"] = True
        if row["kind"] in ("main_lifestyle", "lifestyle") and row["scene"].startswith(
            "Create an empty"
        ):
            row["scene"] = (
                "Show the actual product in use, with realistic support and scale."
            )
        if row["kind"] == "feature":
            row["scene"] = "Show the verified feature in context."
    save(path, plan_data)
    return slots


def api_series(root, args):
    from project import config

    review_mode = config(root).get("review_mode", "quick")
    require(review_mode in ("quick", "standard", "strict"), "invalid review_mode")
    slots = args.slots if args.command == "series" else [args.slot]
    design = read(root / "analysis/image_plan.json")
    for slot in slots:
        row = design["shots"][slot]
        require(
            not any(k.startswith("competitor_refs/") for k in row["roles"]),
            "competitors are for local analysis only",
        )
        require(row["route"] in ("C", "D"), "whole images with product references only")
    from providers.live import profile
    from providers.preflight import approved_scope, pilot_for

    pilot = pilot_for(design, slots[0])
    if pilot in slots:
        slots = [pilot, *(slot for slot in slots if slot != pilot)]
    require(
        all(pilot_for(design, s) == pilot for s in slots),
        "preview each group separately",
    )
    reuse = all("finished" in design["shots"][s] for s in slots)
    require(
        reuse or not any("finished" in design["shots"][s] for s in slots),
        "preview finished and standard shots separately",
    )
    if slots[0] != pilot and not reuse:
        from recovery import optional

        group = "aplus" if pilot.startswith("A-PLUS") else "listing"
        reviews = optional(root, "analysis/series_reviews.json")
        entries = optional(root, "logs/live.json")
        require(
            any(
                r.get("approved_for", r.get("anchor_for")) == group
                and r.get("approved") is True
                and entries.get(t, {}).get("slot", "").split("~")[0] == pilot
                for t, r in reviews.items()
            ),
            f"review and approve pilot {pilot} first",
        )
    name, spec = profile(args.provider)
    primary_route = args.provider or name
    approval = {}
    if args.submit:
        path = root / "analysis/approval.json"
        require(path.is_file(), "record approval in analysis/approval.json")
        approval = read(path)
    scope = approved_scope(
        root, name, spec, design, slots, (approval.get("scope"),) if args.submit else ()
    )
    if args.submit:
        require(
            approval.get("scope") == scope
            and all(
                isinstance(approval.get(k), str) and approval[k].strip()
                for k in ("identity", "storyboard", "consent")
            ),
            "confirm product, storyboard, uploads and budget for this scope",
        )
    # A revision can switch models only with the exact same approved inputs.
    fallback = getattr(args, "fallback", None)
    backup = None
    if fallback:
        alt, alt_spec = profile(fallback)
        require(
            len(slots) == 1
            and (reuse or slots == [pilot] or design["shots"][slots[0]].get("revision"))
            and spec["base_url"] == alt_spec["base_url"]
            and (name, spec["model"]) != (alt, alt_spec["model"]),
            "fallback requires a single pilot or revision on the same relay",
        )
        other_scope = approved_scope(
            root,
            alt,
            alt_spec,
            design,
            slots,
            (approval.get("fallback_scope"),) if args.submit else (),
        )
        other = series(root, slots, "smart", fallback)
        require(len(other.get("requests", [])) == 1, "preview one fresh fallback")
        backup = {
            "provider": alt,
            "scope": other_scope,
            "preview": other["preview"],
            "timeout_seconds": alt_spec.get("timeout_seconds"),
            "request": other["requests"][0],
        }
        if args.submit:
            require(
                approval.get("fallback_scope") == other_scope
                and approval.get("fallback_preview") == other["preview"]
                and str(approval.get("fallback_consent") or "").strip(),
                "confirm alternate request, references, model, origin and timeout before sending",
            )
    primary = None
    if backup:
        primary = series(root, slots, "smart", primary_route)
        require(len(primary.get("requests", [])) == 1, "preview one fresh primary")
        first = primary["requests"][0]
        require(
            all(
                first.get(key) == backup["request"].get(key)
                for key in (
                    "slot",
                    "references",
                    "edit_source",
                    "visual_anchor",
                    "pilot_review",
                    "edit_mask",
                    "corrections",
                    "artwork",
                    "preserve",
                )
            ),
            "fallback would change the edit target or references",
        )
    result = (
        primary
        if primary is not None and not args.submit
        else series(root, slots, "smart", primary_route, args.submit)
    )
    if backup:
        if not args.submit:
            local = "prompts/series-" + backup["preview"] + ".json"
            save(root / local, [backup["request"]])
            from handoff import storyboard

            backup["storyboard"] = storyboard(root, design, [backup["request"]])
            backup["details"] = local
            backup["request"] = {
                k: v for k, v in backup["request"].items() if k != "prompt"
            }
            result["fallback"] = backup
        else:
            prior = result["results"].get(slots[0], {})
            if prior.get("status") == "not_sent" and prior.get("phase") == "connect":
                result = series(root, slots, "smart", fallback, backup["preview"])
                result["failed_connection"] = {
                    "provider": name,
                    "model": spec["model"],
                    "error": prior["error"],
                    "sent_bytes": 0,
                }
                name, spec, scope = alt, alt_spec, other_scope
    if result.get("requests"):
        from handoff import storyboard

        result["storyboard"] = storyboard(root, design, result["requests"])
        if reuse and not args.submit:
            from aplus import shared_reference_slots

            repeated = shared_reference_slots(design["shots"], result["requests"])
            if repeated:
                result["aplus_reference_review"] = repeated
    if result.get("requests") and getattr(args, "brief", False):
        local = "prompts/series-" + result["preview"] + ".json"
        save(root / local, result["requests"])
        result["details"] = local
        result["requests"] = [
            {k: v for k, v in req.items() if k != "prompt"}
            for req in result["requests"]
        ]
    if getattr(args, "brief", False) and result.get("results"):
        result["results"] = {
            key: {
                k: v
                for k, v in row.items()
                if k
                in (
                    "status",
                    "file",
                    "body_bytes",
                    "elapsed",
                    "native_size",
                    "native_file",
                    "requested_size",
                    "resolution_warning",
                    "protected_pixels_match",
                    "upscaled",
                    "error",
                    "phase",
                    "action",
                    "http_status",
                    "reason",
                    "connection_attempts",
                    "sent_bytes",
                    "endpoint",
                )
            }
            for key, row in result["results"].items()
        }
    # Ledger entries are durable before this offline step. A local export
    # problem must never turn a paid success into a retry.
    if args.submit and result.get("results"):
        from handoff import handoff

        for row in result["results"].values():
            if row["status"] != "candidate":
                continue
            token = Path(row["file"]).stem.rsplit("-", 1)[-1]
            row["token"] = token
            try:
                row["ready"] = handoff(root, [token])["files"][0]
            except (ValueError, OSError, KeyError, TypeError) as exc:
                row["handoff_error"] = str(exc)
    task = usage(root)
    if result.get("requests"):
        if demand_grant(root):
            result["requested_tokens"] = [row["token"] for row in result["requests"]]
            if backup:
                result["fallback_requested_tokens"] = [backup["request"]["token"]]
        count = len(result["requests"])
        remaining = task["remaining"]
        if task["available"] is not None:
            result["after_batch_available"] = max(0, task["available"] - count)
        result["after_batch_remaining"] = (
            None if remaining is None else remaining - count
        )
    return dict(
        result,
        review_mode=review_mode,
        scope=scope,
        pilot=None if reuse else pilot,
        provider=name,
        model=spec["model"],
        connect_seconds=10,
        timeout_seconds=spec.get("timeout_seconds"),
        task=task,
    )


def deliver(root):
    from project import sha
    from selection import verify_selection

    review = board(root)
    require(review["status"] == "reviewed", "complete collection review")
    ledger = read(root / "logs/live.json")
    choices = {}
    for path in (root / "reports").glob("choice-*.json"):
        decision = read(path)
        choices[(decision["slot"], decision["sha256"])] = decision["token"]
    files = {}
    design = read(root / "analysis/image_plan.json")
    cache = {}
    from aplus import selected_mobile, shared_slots
    from handoff import LIMIT
    from project import image_filename

    shared = shared_slots(design["shots"])
    for index, slot in enumerate(design["shots"], 1):
        source = root / "candidates/selection" / (slot + ".jpg")
        require(
            source.stat().st_size <= LIMIT,
            "oversized legacy JPEG: choose again before review",
        )
        token = choices[(slot, sha(source))]
        require(ledger[token]["slot"].split("~")[0] == slot, "wrong selection")
        verify_selection(root, token, ledger, design, cache)
        name = image_filename(root, index)
        files[name] = source
        if slot in shared:
            files[Path(name).stem + "-mobile.jpg"] = selected_mobile(root, slot, source)
    out = root / "output" / digest([review["review"], list(files)])
    out.mkdir(exist_ok=True)
    for name, source in files.items():
        target = out / name
        if not target.exists():
            with target.open("xb") as stream:
                stream.write(source.read_bytes())
        require(sha(target) == sha(source), "delivery changed")
    return {"directory": str(out), "files": list(files)}


def run(args):
    root = Path(args.project).expanduser()
    cmd = args.command
    if cmd == "batch":
        summary = []
        for project in args.projects:
            try:
                result = run(
                    argparse.Namespace(
                        project=project,
                        command="render",
                        slot=args.slot,
                        font=args.font,
                    )
                )
                summary.append({"project": project, "version": result})
            except (OSError, ValueError, KeyError, TypeError, cv2.error) as exc:
                summary.append({"project": project, "blocked": str(exc)})
        return summary
    if cmd == "inspect":
        files = [Path(args.file), *getattr(args, "more", [])]
        if len(files) == 1:
            return check(files[0])
        reports = []
        for f in files:
            try:
                reports.append(dict(file=f.name, **check(f)))
            except (ValueError, OSError, cv2.error) as exc:
                reports.append({"file": f.name, "errors": [type(exc).__name__]})
        return reports
    if cmd == "compare":
        return compare(
            args.reference,
            args.candidate,
            args.mask,
            args.candidate_mask,
            args.same_view,
            args.exact,
        )
    if cmd == "peek" or (
        cmd in ("image-note", "image-notes") and not (root / "state.json").exists()
    ):
        require(
            root.resolve() != Path.cwd().resolve(), "set -p to a private SKU directory"
        )
        with locked(root) as root:
            if cmd == "peek":
                from intake import peek

                return peek(root, args)
            from image_notes import list_notes, note_image

            stage = root / ".intake"
            require((stage / "issued.json").is_file(), "run peek first")
            if cmd == "image-notes":
                result = list_notes(stage, args.source)
            else:
                result = note_image(
                    stage,
                    args.source,
                    args.fact,
                    args.uncertain,
                    args.evidence,
                    args.update,
                    origin=args.origin,
                    form=args.form,
                    match=args.match,
                    use=args.use,
                    trust=args.trust,
                )
            result["file"] = ".intake/" + result["file"]
            return result
    require(cmd == "init" or (root / "state.json").is_file(), "initialize SKU first")
    with locked(root) as root:
        if cmd == "init":
            return init(root)
        start = time.monotonic()
        state = read(root / "state.json")
        require(state["sku"] == root.name, "SKU mismatch")
        # An estimate neither changes the plan nor needs a candidate checkpoint.
        if cmd == "aplus" and args.estimate:
            from aplus_design import estimate

            require(not args.mobile_only, "estimate new modules only")
            return estimate(
                root,
                args.modules,
                args.tier,
                separate=args.separate,
                outline=args.outline,
            )
        key = getattr(args, "slot", getattr(args, "version", "project"))
        try:
            if cmd == "on-demand":
                result = set_on_demand(
                    root,
                    args.evidence,
                    replace_fixed=args.replace_fixed,
                    versions=args.include_version,
                )
            elif cmd == "resume":
                from recovery import resume

                result = resume(root)
                if args.brief:
                    result = {
                        **{
                            k: result[k]
                            for k in (
                                "requests",
                                "task",
                                "first_pass",
                                "preview_budget",
                                "fact_reviews",
                                "resolution_warnings",
                                "next",
                                "review",
                                "without_candidate",
                                "unanchored",
                                "pilot_mismatches",
                                "reconfirm_pilots",
                            )
                        },
                        "unknown_count": len(result["unknown"]),
                        "damaged_count": len(result["damaged"]),
                    }
            elif cmd == "restore":
                from revisions import restore

                result = restore(root, args.token)
            elif cmd == "confirm-pilot":
                from selection import confirm_pilot

                result = confirm_pilot(root, args.token, args.evidence, args.upload_to)
            elif cmd == "handoff":
                from handoff import handoff

                result = handoff(
                    root,
                    args.tokens,
                    confirmation=args.pack,
                    checks=args.checks,
                    mobile_focus=args.mobile_focus,
                    desktop_focus=args.desktop_focus,
                )
            elif cmd == "preview":
                from recovery import preview

                result = preview(
                    root,
                    args.keys,
                    crop=args.crop,
                    repeat=args.repeat,
                    detail=args.detail,
                    native=args.native,
                    texture=args.texture,
                )
            elif cmd == "image-note":
                from image_notes import note_image

                result = note_image(
                    root,
                    args.source,
                    args.fact,
                    args.uncertain,
                    args.evidence,
                    args.update,
                    origin=args.origin,
                    form=args.form,
                    match=args.match,
                    use=args.use,
                    trust=args.trust,
                )
            elif cmd == "image-notes":
                from image_notes import list_notes

                result = list_notes(root, args.source)
            elif cmd == "source-report":
                from source_review import report

                result = report(root, full=args.full)
            elif cmd == "feature":
                from features import update

                result = update(
                    root, args.key, args.value, args.status, args.evidence, args.source
                )
            elif cmd == "decide":
                from recovery import decide

                result = decide(
                    root, args.token, args.verdict, args.evidence, args.regression
                )
            elif cmd == "scan":
                result = scan(root)
            elif cmd == "reuse":
                from finished import bind

                result = bind(root, args)
            elif cmd == "plan":
                require(
                    args.kinds
                    or args.sequence
                    or read(root / "analysis/competitor_analysis.json").get("designs"),
                    "supply a storyboard or explicit shot types",
                )
                result = api_plan(root, plan(root, args.kinds, args.sequence))
            elif cmd == "links":
                result = cache_status(root, links(root, args.urls))
            elif cmd == "ingest":
                result = ingest(root)
            elif cmd == "aplus":
                if args.mobile_only:
                    from aplus import mobile_only

                    require(
                        not args.modules
                        and not args.separate
                        and not args.outline
                        and args.tier == "premium",
                        "choose only one mobile replacement",
                    )
                    slots = mobile_only(root, args.mobile_only)
                else:
                    slots = module_plan(
                        root,
                        args.modules,
                        args.tier,
                        separate=args.separate,
                        outline=args.outline,
                    )
                result = api_plan(root, slots)
            elif cmd == "proof":
                result = proof(root)
            elif cmd == "choose":
                result = choose(root, args.token, args.evidence)
            elif cmd == "deliver":
                result = deliver(root)
            elif cmd == "board":
                result = board(root)
            elif cmd in ("series", "generate"):
                result = api_series(root, args)
            elif cmd == "revise" and args.licensed:
                from revisions import stage_licensed

                require(
                    not any(
                        (
                            args.upload_to,
                            args.change,
                            args.keep,
                            args.drop,
                            args.hard_mask,
                            args.clear_mask,
                            args.only,
                        )
                    ),
                    "licensed edits use the exact recorded grant only",
                )
                result = stage_licensed(root, args.slot)
            elif cmd == "revise":
                from revisions import revise

                result = revise(
                    root,
                    args.slot,
                    args.change,
                    base=args.base,
                    upload_to=args.upload_to,
                    keep=args.keep,
                    drop=args.drop,
                    hard_mask=args.hard_mask,
                    clear_mask=args.clear_mask,
                    only=args.only,
                )
            elif cmd == "acknowledge":
                result = acknowledge(root, args.tokens, args.evidence)
            elif cmd == "reserve-switch":
                result = reserve_switch(root, args.tokens, args.evidence)
            elif cmd == "prompt":
                s, row = job(root, args.slot)
                result = prompt(root, args.slot, s, row)
            elif cmd == "render":
                result = render(
                    root, args.slot, args.font, white=getattr(args, "white", False)
                )
            elif cmd == "review":
                result = review_version(root, args.version)
            elif cmd == "export":
                result = export(root, args.version, args.format)
            elif cmd == "best":
                result = best(root, args.slot)
            elif cmd == "repair":
                result = repair(root, args.version, args.issue, args.apply)
            elif cmd == "mock":
                result = simulate(
                    root, args.slot, args.op, args.strategy, args.count, args.fault
                )
            elif cmd == "feedback":
                data = {
                    "version": args.version,
                    "action": args.action,
                    "reason": args.reason,
                    "at": time.time(),
                }
                require(
                    any(
                        x.name == args.version + ".json"
                        for x in (root / "reports").iterdir()
                    ),
                    "unknown candidate",
                )
                save(root / "logs" / ("feedback-" + digest(data)[:16] + ".json"), data)
                result = data
            elif cmd == "status":
                ledger = root / "logs/mock.json"
                rows = list(read(ledger).values()) if ledger.exists() else []
                live = root / "logs/live.json"
                calls = len(read(live)) if live.exists() else 0
                exports = list((root / "output").glob("*/*"))
                return {
                    "state": state,
                    "mock_attempts": sum(len(r["attempts"]) for r in rows),
                    "simulated_reserved": sum(
                        float(r["quote"]) for r in rows if r["status"] != "offline"
                    ),
                    "command_seconds": state.get("command_seconds", {}),
                    "api_calls": calls,
                    "task": usage(root),
                    "api_cost": None if calls else 0,
                    "failed_api_cost": None if calls else 0,
                    "total_cost": None,
                    "exports": len(exports),
                    "cost_per_accepted": None,
                }
            else:
                raise ValueError("unknown command")
            status = "done"
            if cmd in ("board", "review"):
                status = result.get("status", status)
            elif cmd in ("series", "generate"):
                if any(
                    e["status"] != "candidate"
                    for e in result.get("results", {}).values()
                ):
                    status = (
                        "reconcile"
                        if any(
                            r["status"] == "unknown" for r in result["results"].values()
                        )
                        else "stopped"
                    )
                elif result.get("review_required"):
                    status = "review"
                elif result.get("preview"):
                    status = "preview"
            state["jobs"][cmd + "/" + key] = {
                "status": status,
                "result": result if cmd in ("render", "export", "plan") else None,
            }
            return result
        except Exception as e:
            state["jobs"][cmd + "/" + key] = {
                "status": "interrupted",
                "error": type(e).__name__,
            }
            raise
        finally:
            if cmd != "status":
                elapsed = time.monotonic() - start
                state["active_seconds"] += elapsed
                times = state.setdefault("command_seconds", {})
                times[cmd] = times.get(cmd, 0) + elapsed
                save(root / "state.json", state)
                # A feature correction updates metadata only. Full resume verifies
                # every image hash, so leave it for explicit recovery.
                if cmd in (
                    "restore",
                    "revise",
                    "choose",
                    "decide",
                    "board",
                    "generate",
                    "series",
                    "reserve-switch",
                    "acknowledge",
                    "plan",
                    "reuse",
                    "aplus",
                    "deliver",
                ) and not (
                    cmd in ("generate", "series")
                    and not args.submit
                    and state["jobs"][cmd + "/" + key]["status"] == "preview"
                ):
                    from recovery import resume

                    try:
                        resume(root, checkpoint=True)
                    except (ValueError, KeyError, TypeError, OSError) as exc:
                        import sys

                        print(
                            f"Checkpoint incomplete ({type(exc).__name__}). Inspect ledger before resuming.",
                            file=sys.stderr,
                        )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--project", "-p", default=".", help="private projects/SKU path"
    )
    sub = parser.add_subparsers(dest="command", required=True)
    for cmd in (
        "init",
        "on-demand",
        "resume",
        "restore",
        "preview",
        "peek",
        "handoff",
        "confirm-pilot",
        "image-note",
        "image-notes",
        "source-report",
        "feature",
        "decide",
        "scan",
        "status",
        "plan",
        "reuse",
        "links",
        "ingest",
        "aplus",
        "proof",
        "choose",
        "prompt",
        "generate",
        "series",
        "reserve-switch",
        "acknowledge",
        "revise",
        "deliver",
        "board",
        "inspect",
        "compare",
        "review",
        "repair",
        "best",
        "feedback",
    ):
        p = sub.add_parser(cmd)
        if cmd == "on-demand":
            p.add_argument(
                "--replace-fixed",
                type=int,
                metavar="OLD_LIMIT",
                help="Explicitly replace this project's confirmed count cap",
            )
            p.add_argument(
                "--include-version",
                action="append",
                default=[],
                metavar="NAME",
                help="Also migrate this version's matching cap",
            )
            action = p.add_mutually_exclusive_group(required=True)
            action.add_argument(
                "--evidence",
                help="Explicit user consent for this project without a request cap",
            )
            action.add_argument(
                "--stop",
                action="store_true",
                help="Stop on-demand generation for all versions",
            )
        if cmd == "restore":
            p.add_argument("token")
        if cmd == "resume":
            p.add_argument("--brief", action="store_true", default=True)
            p.add_argument("--full", dest="brief", action="store_false")
        if cmd == "confirm-pilot":
            p.add_argument("token")
            p.add_argument("--evidence", required=True)
            p.add_argument("--upload-to")
        if cmd == "handoff":
            p.add_argument("tokens", nargs="+")
            p.add_argument(
                "--checks",
                action="store_true",
                help="List visual checks for these candidates only. Does not inspect or regenerate them.",
            )
            p.add_argument("--desktop-focus", nargs=2, type=float, metavar=("X", "Y"))
            p.add_argument("--mobile-focus", nargs=2, type=float, metavar=("X", "Y"))
            p.add_argument(
                "--pack",
                metavar="USER_SELECTION",
                help="Zip exactly the versions explicitly accepted by the user",
            )
        if cmd == "peek":
            p.add_argument(
                "--kind",
                choices=("self_photos", "supplier_photos", "competitor_refs"),
                default="supplier_photos",
            )
            p.add_argument("--offset", type=int, default=0)
        if cmd in ("preview", "peek"):
            p.add_argument("keys", nargs="+")
            p.add_argument("--crop", nargs=4, type=int)
            p.add_argument("--detail", action="store_true")
            p.add_argument("--native", action="store_true")
            p.add_argument(
                "--texture",
                action="store_true",
                help="2560 px / 1.5 MB material review",
            )
            p.add_argument("--repeat", action="store_true")
        if cmd == "source-report":
            p.add_argument("--full", action="store_true")
        if cmd == "image-notes":
            p.add_argument("--source")
        if cmd == "image-note":
            p.add_argument("source", help="project image key or candidate token")
            p.add_argument("--fact", action="append", default=[], metavar="FIELD=VALUE")
            p.add_argument("--uncertain", action="append", default=[])
            p.add_argument("--evidence", required=True)
            from source_review import FORMS, MATCHES, ORIGINS, USES

            p.add_argument("--origin", choices=ORIGINS)
            p.add_argument("--form", choices=FORMS)
            p.add_argument("--match", choices=MATCHES)
            p.add_argument("--use", choices=USES)
            p.add_argument("--trust", action="append", metavar="VISIBLE_FIELD")
            p.add_argument("--update", action="store_true")
        if cmd == "feature":
            p.add_argument("key")
            p.add_argument("value")
            p.add_argument(
                "--status",
                choices=("confirmed", "approximate", "unknown"),
                required=True,
            )
            p.add_argument("--source", choices=("user", "photo"), required=True)
            p.add_argument("--evidence", required=True)
        if cmd == "decide":
            p.add_argument("token")
            p.add_argument("verdict", choices=("pass", "revise", "regression"))
            p.add_argument("--evidence", required=True)
            p.add_argument("--regression", action="append", default=[])
        if cmd == "series":
            p.add_argument("slots", nargs="+")
            p.add_argument("--mode", choices=["smart"], default="smart")
        if cmd == "revise":
            p.add_argument("slot")
            source = p.add_mutually_exclusive_group()
            source.add_argument("--base")
            source.add_argument(
                "--licensed",
                action="store_true",
                help="stage a one-shot target from analysis/licensed_edits.json",
            )
            p.add_argument("--upload-to")
            p.add_argument(
                "--change",
                nargs=2,
                metavar=("FIELD", "INSTRUCTION"),
                action="append",
                default=[],
            )
            p.add_argument(
                "--only",
                action="store_true",
                help="keep the selected base and request only the listed changes",
            )
            p.add_argument("--keep", action="append", default=[])
            p.add_argument("--drop", action="append", default=[])
            masks = p.add_mutually_exclusive_group()
            masks.add_argument("--hard-mask", metavar="PNG_NAME")
            masks.add_argument("--clear-mask", action="store_true")
        if cmd in ("reserve-switch", "acknowledge"):
            p.add_argument("tokens", nargs="+")
            p.add_argument("--evidence", required=True)
        if cmd in ("generate", "series"):
            p.add_argument("--provider", choices=SELECTORS)
            p.add_argument("--fallback", choices=SELECTORS)
            p.add_argument("--submit")
            p.add_argument("--brief", action="store_true", default=True)
            p.add_argument("--full", dest="brief", action="store_false")
        if cmd in ("generate", "prompt", "best"):
            p.add_argument("slot")
        if cmd in ("review", "repair", "feedback"):
            p.add_argument("version")
        if cmd == "reuse":
            target = p.add_mutually_exclusive_group(required=True)
            target.add_argument(
                "--kind",
                nargs="+",
                choices=(
                    "main",
                    "main_lifestyle",
                    "white",
                    "lifestyle",
                    "feature",
                    "detail",
                    "dimensions",
                    "contents",
                    "comparison",
                    "interaction",
                ),
            )
            target.add_argument("--aplus", nargs="*", metavar="MODULE")
            p.add_argument("--tier", choices=("premium", "basic"), default="premium")
            target.add_argument("--slots", nargs="+")
            p.add_argument(
                "--ref", action="append", required=True, metavar="TOKEN_OR_FILE"
            )
            p.add_argument("--evidence", required=True)
            p.add_argument("--upload-to", required=True)
            p.add_argument("--visible", action="append", default=[])
            p.add_argument("--new-style", action="store_true")
            p.add_argument("--native", action="store_true")
            p.add_argument("--edit")
        if cmd == "plan":
            p.add_argument("kinds", nargs="*")
            p.add_argument("--sequence", action="store_true")
        if cmd == "links":
            p.add_argument("urls", nargs="+")
        if cmd in ("aplus", "reuse"):
            p.add_argument("--outline", action="store_true")
        if cmd == "aplus":
            p.add_argument("--estimate", action="store_true")
            p.add_argument("--tier", choices=("premium", "basic"), default="premium")
            p.add_argument("modules", nargs="*")
            p.add_argument("--separate", action="store_true")
            p.add_argument("--mobile-only", metavar="DESKTOP_SLOT")
        if cmd == "choose":
            p.add_argument("token")
            p.add_argument("evidence")
        if cmd == "inspect":
            p.add_argument("file")
            p.add_argument("more", nargs="*", type=Path)
        if cmd == "compare":
            p.add_argument("reference", type=Path)
            p.add_argument("candidate", type=Path)
            p.add_argument("--mask", type=Path)
            p.add_argument("--candidate-mask", type=Path)
            p.add_argument(
                "--exact",
                action="store_true",
                help="alert on any changed opaque interior pixel",
            )
            p.add_argument(
                "--same-view",
                action="store_true",
                help="same angle; without two masks, exact framing required",
            )
        if cmd == "repair":
            p.add_argument("issue")
            p.add_argument("--apply", action="store_true")
        if cmd == "feedback":
            p.add_argument("action", choices=("accept", "reject", "revoke", "suggest"))
            p.add_argument("reason")
    args = parser.parse_args(argv)
    try:
        require(
            args.command not in ("render", "batch", "mock", "export")
            and not (args.command == "repair" and args.apply),
            "local creation and legacy export disabled",
        )
        if args.command == "choose":
            require("-" not in args.token, "select an API candidate")
        batch_result = run(args)
        print(json.dumps(batch_result, ensure_ascii=False, indent=2))
        if (
            args.command == "inspect"
            and isinstance(batch_result, list)
            and any(r["errors"] for r in batch_result)
        ):
            parser.exit(2)
        if args.command in ("generate", "series") and any(
            e["status"] != "candidate" for e in batch_result.get("results", {}).values()
        ):
            parser.exit(2)
        if args.command == "batch" and any("blocked" in item for item in batch_result):
            parser.exit(2)
    except (
        ValueError,
        OSError,
        KeyError,
        TypeError,
        NotImplementedError,
        cv2.error,
    ) as exc:
        parser.exit(2, f"{type(exc).__name__}: {exc}\n")


if __name__ == "__main__":
    main()
