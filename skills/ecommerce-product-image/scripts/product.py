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
from providers.live import choose, generate, series
from references_inbox import ingest, links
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
    require(cmd == "init" or (root / "state.json").is_file(), "initialize SKU first")
    with locked(root) as root:
        if cmd == "init":
            return init(root)
        start = time.monotonic()
        state = read(root / "state.json")
        require(state["sku"] == root.name, "SKU mismatch")
        key = getattr(args, "slot", getattr(args, "version", "project"))
        try:
            if cmd == "scan":
                result = scan(root)
            elif cmd == "plan":
                result = plan(root, args.kinds, args.sequence)
            elif cmd == "links":
                result = links(root, args.urls)
            elif cmd == "ingest":
                result = ingest(root)
            elif cmd == "aplus":
                result = module_plan(root, args.modules, args.tier)
            elif cmd == "proof":
                result = proof(root)
            elif cmd == "choose":
                result = choose(root, args.token, args.evidence)
            elif cmd == "board":
                result = board(root)
            elif cmd == "series":
                result = series(root, args.slots, args.mode, args.provider, args.submit)
            elif cmd == "generate":
                result = generate(root, args.slot, args.provider, args.submit)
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
                    "api_calls": calls,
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
            elif cmd == "series":
                if any(
                    e["status"] != "candidate"
                    for e in result.get("results", {}).values()
                ):
                    status = "reconcile"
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
                state["active_seconds"] += time.monotonic() - start
                save(root / "state.json", state)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--project", "-p", default=".", help="private projects/SKU path"
    )
    sub = parser.add_subparsers(dest="command", required=True)
    for cmd in (
        "batch",
        "init",
        "scan",
        "status",
        "plan",
        "links",
        "ingest",
        "aplus",
        "proof",
        "choose",
        "render",
        "prompt",
        "generate",
        "series",
        "board",
        "inspect",
        "compare",
        "review",
        "export",
        "repair",
        "best",
        "mock",
        "feedback",
    ):
        p = sub.add_parser(cmd)
        if cmd == "series":
            p.add_argument("slots", nargs="+")
            p.add_argument("--mode", choices=["smart", "fast", "fine"], default="smart")
        if cmd in ("generate", "series"):
            p.add_argument("--provider", choices=("gemini", "gpt_image"))
            p.add_argument("--submit")
        if cmd in ("render", "generate", "prompt", "mock", "best", "batch"):
            p.add_argument("slot")
        if cmd in ("review", "export", "repair", "feedback"):
            p.add_argument("version")
        if cmd == "plan":
            p.add_argument("kinds", nargs="*")
            p.add_argument("--sequence", action="store_true")
        if cmd == "links":
            p.add_argument("urls", nargs="+")
        if cmd == "aplus":
            p.add_argument("--tier", choices=("premium", "basic"), default="premium")
            p.add_argument("modules", nargs="*")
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
        if cmd == "batch":
            p.add_argument("projects", nargs="+")
        if cmd == "render":
            p.add_argument(
                "--white",
                action="store_true",
                help="separate pure white alternate for a mixed hero",
            )
        if cmd in ("render", "batch"):
            p.add_argument("--font", type=Path)
        if cmd == "export":
            p.add_argument("--format", choices=("png", "jpg"), default="png")
        if cmd == "repair":
            p.add_argument("issue")
            p.add_argument("--apply", action="store_true")
        if cmd == "feedback":
            p.add_argument("action", choices=("accept", "reject", "revoke", "suggest"))
            p.add_argument("reason")
        if cmd == "mock":
            p.add_argument("op")
            p.add_argument("--strategy")
            p.add_argument("--count", type=int, default=1)
            p.add_argument("--fault", choices=("offline", "timeout"))
    args = parser.parse_args(argv)
    try:
        batch_result = run(args)
        print(json.dumps(batch_result, ensure_ascii=False, indent=2))
        if (
            args.command == "inspect"
            and isinstance(batch_result, list)
            and any(r["errors"] for r in batch_result)
        ):
            parser.exit(2)
        if args.command == "series" and any(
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
