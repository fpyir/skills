import argparse
import json
import sqlite3
import subprocess
import sys
from dataclasses import asdict, replace
from pathlib import Path

import history
import propagation
import publish
from common import Stack, api, git, ref, run
from discovery import inventory, local_repo, resolve


def metadata(path: str) -> dict:
    try:
        values = json.loads(Path(path).read_text())
    except (OSError, ValueError) as error:
        raise argparse.ArgumentTypeError(str(error)) from error
    fields = {"title": str, "body": str, "assignee": str, "labels": list, "draft": bool}
    if not isinstance(values, dict):
        raise ValueError("Expected a JSON object keyed by branch")
    for branch, entry in values.items():
        if (not isinstance(entry, dict)
                or any(not isinstance(entry.get(k), t) for k, t in fields.items())
                or not all(isinstance(label, str) for label in entry["labels"])
                or not entry["title"].strip()):
            raise ValueError(f"{branch} needs title, body, assignee, labels and draft")
    return values


def arguments():
    parser = argparse.ArgumentParser(description="Inspect and manage GitHub PR stacks")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("list", "show", "history", "note", "push", "update", "merge", "publish",
                 "insert", "reorder", "split", "fold", "resume", "restore"):
        cmd = commands.add_parser(name)
        cmd.add_argument("--json", action="store_true")
        if name == "restore":
            continue
        cmd.add_argument("--repo", metavar="OWNER/REPO")
        if name == "list":
            cmd.add_argument("--limit", type=int)
            continue
        if name == "insert":
            cmd.add_argument("branch")
            cmd.add_argument("--after", dest="selector", required=True)
        elif name != "resume":
            cmd.add_argument("selector", nargs="?")
        if name == "note":
            cmd.add_argument("text")
        if name in ("show", "history", "note"):
            continue
        cmd.add_argument("--preview", action="store_true")
        if name == "merge":
            cmd.add_argument("--method", choices=("squash", "rebase", "merge"), default="squash")
            continue
        cmd.add_argument("--allow-others", action="store_true")
        if name == "update":
            cmd.add_argument("--after")
        if name in ("publish", "insert", "split"):
            cmd.add_argument("--metadata", type=metadata, default={})
        if name == "reorder":
            cmd.add_argument("order", nargs="+")
        if name == "split":
            cmd.add_argument("--before", dest="branch", required=True)
            cmd.add_argument("--cut", required=True)
        if name == "fold":
            cmd.add_argument("--into", required=True)
    args = parser.parse_args()
    if args.command == "list" and args.limit is not None and args.limit < 1:
        parser.error("--limit must be positive")
    return args


def summary(stack: Stack) -> dict:
    return {
        **asdict(stack),
        "open": sum(layer.state == "OPEN" for layer in stack.layers),
        "updated": max((layer.updated for layer in stack.layers), default=""),
    }


def show(stack: Stack, index: int | None) -> dict:
    notes = [entry["note"] for entry in history.read(stack) if "note" in entry]
    return {
        **summary(stack),
        "position": index + 1 if index is not None else None,
        "parent": stack.layers[index].base if index is not None else None,
        "descendants": [layer.branch for layer in stack.layers[index + 1:]] if index is not None else [],
        "tip": stack.layers[-1].branch,
        "note": notes[-1] if notes else None,
    }


def describe(stack: dict) -> str:
    number = f"stack:{stack['number']}" if stack["number"] else "unlinked"
    lines = [f"{stack['repo']} {number} on {stack['trunk']}  {stack['open']} open  {stack['updated']}".rstrip()]
    for i, layer in enumerate(stack["layers"], 1):
        marker = ">" if i == stack.get("position") else " "
        state = "QUEUED" if layer["queued"] else "DRAFT" if layer["draft"] else layer["state"]
        details = [state, layer["author"], layer["checks"], layer["reviews"], layer["url"], layer["path"]]
        lines.append(f"{marker} {i}. {layer['branch']} <- {layer['base']}  " + " ".join(filter(None, details)))
    if "position" in stack:
        if stack["position"]:
            lines.append(f"Parent: {stack['parent']}  Descendants: {', '.join(stack['descendants']) or 'none'}")
        lines.append(f"Tip: {stack['tip']}")
        if stack["tracked"] and stack["tracked"] != tuple(l["branch"] for l in stack["layers"]):
            lines.append(f"Local order: {', '.join(stack['tracked'])}")
    if stack.get("note"):
        lines.append(f"Note: {stack['note']}")
    return "\n".join(lines)


def merge(stack: Stack, index: int | None, args) -> dict:
    if not stack.number:
        raise RuntimeError("Select a published GitHub stack")
    target = stack.number
    if index is not None:
        layer = stack.layers[index]
        if layer.state != "OPEN":
            raise RuntimeError("Select an open PR to merge through")
        target = layer.pr
    elif args.selector != f"stack:{stack.number}":
        raise RuntimeError("Select a PR or use stack:N for the whole stack")
    layers = stack.layers if index is None else stack.layers[:index + 1]
    selected = [layer for layer in layers if layer.state == "OPEN"]
    result = {"branches": [l.branch for l in selected], "merge": [l.pr for l in selected], "method": args.method}
    if not selected or any(l.queued or l.draft for l in selected):
        raise RuntimeError(f"Select a nonempty range of ready, unqueued PRs: {result}")
    if not args.preview:
        result["message"] = run("gh", "stack", "merge", str(target), "--yes", f"--{args.method}")
    return result


def check_update(before: Stack, after: Stack, result: dict):
    if [(l.pr, l.branch, l.base) for l in before.layers] != [(l.pr, l.branch, l.base) for l in after.layers]:
        raise RuntimeError("Stack membership or base changed during update")
    for layer in after.layers:
        if layer.branch not in result["heads"]:
            continue
        head = result["heads"][layer.branch]
        if layer.local != head or (layer.pr and layer.sha != head):
            raise RuntimeError(f"{layer.branch} differs from the prepared head {head}")
        if layer.branch in result["bases"]:
            git("merge-base", "--is-ancestor", result["bases"][layer.branch], head)


def execute(stack: Stack, index: int | None, args) -> dict:
    command = args.command
    if command == "merge":
        return merge(stack, index, args)
    if command == "resume":
        return publish.resume(args)
    if command not in ("push", "update"):
        return publish.publish(stack, index, args)

    if command == "update":
        index = None
        if args.after:
            parent, index = resolve(args.after, stack.repo)
            if index is None or history.snapshot(parent) != history.snapshot(stack):
                raise RuntimeError("Choose one parent from this stack with --after")
    elif index is None or stack.layers[index].state != "OPEN":
        raise RuntimeError("Select one open PR to push")

    prs = [l for l in stack.layers if l.state == "OPEN"]
    link = not stack.number and len(prs) > 1
    if link and not args.preview and not args.allow_others and any(l.author != stack.viewer for l in prs):
        raise RuntimeError("Get permission to link the mixed-author chain, then use --allow-others")
    result = propagation.update(stack, index, push=command == "push", preview=args.preview,
                                allow_others=args.allow_others)
    if link:
        result["link"] = [l.pr for l in prs]
        result["approval"].update({l.branch: l.author for l in prs if l.author != stack.viewer})
        if not args.preview:
            linked = api(f"repos/{stack.repo}/stacks", "POST", {"pull_requests": result["link"]})
            result["number"] = linked["number"]
    return result


def mutate(stack: Stack, index: int | None, args) -> dict:
    if stack.repo.lower() != (local_repo() or "").lower():
        raise RuntimeError(f"Run this operation in a clone of {stack.repo}")
    if args.command != "resume":
        active = tuple(l.branch for l in stack.layers if l.state != "MERGED")
        merged = {l.branch for l in stack.layers if l.state == "MERGED"}
        local = tuple(b for b in stack.tracked if b not in merged)
        if local and local != active:
            raise RuntimeError(f"Choose which order to keep. GitHub: {active}. Local: {local}")
        if ref(publish.PENDING):
            raise RuntimeError("Finish the pending operation with resume first")
    if args.preview:
        return execute(stack, index, args)

    result = {}
    after = stack
    try:
        result = execute(stack, index, args)
        number = result.get("number", stack.number)
        target = f"stack:{number}" if number else result.get("tip", stack.layers[-1].branch)
        after, _ = resolve(target, stack.repo)
        if args.command in ("update", "push"):
            check_update(stack, after, result)
        if args.command == "merge":
            merged = [l for l in after.layers if l.pr in result["merge"]]
            if len(merged) != len(result["merge"]) or any(l.state != "MERGED" and not l.queued for l in merged):
                raise RuntimeError("GitHub has not confirmed merge or queue entry")
            result["queued"] = [l.pr for l in merged if l.queued]
            result["merged"] = [l.pr for l in merged if l.state == "MERGED"]
    except (RuntimeError, OSError, ValueError, subprocess.CalledProcessError):
        operation = ref(publish.PENDING)
        if after is stack:
            try:
                after, _ = resolve(stack.layers[-1].branch, stack.repo)
            except RuntimeError:
                after = replace(stack, layers=[replace(l, local=ref(f"refs/heads/{l.branch}")) for l in stack.layers])
        if operation or result or history.snapshot(stack) != history.snapshot(after):
            history.record(stack, after, args.command, result="partial", operation=operation,
                           branches=result.get("branches", [l.branch for l in stack.layers]),
                           remaining="Run resume" if operation else "Inspect affected refs and worktrees before retrying")
        raise

    if history.snapshot(stack) != history.snapshot(after) or result.get("operation_id"):
        history.record(stack, after, result.get("intent", args.command), branches=result["branches"],
                       operation=result.get("operation_id"), remaining=result.get("deferred", []))
    if result.get("operation_id"):
        publish.finish()
    result["stack"] = summary(after)
    return result


def dispatch(args):
    if args.command == "list":
        items = inventory(args.repo, args.limit)
        for section in ("published", "local"):
            items[section] = [summary(stack) for stack in items[section]]
        return items
    if args.command == "restore":
        return propagation.restore()
    if args.command == "resume":
        stack = publish.pending()
        if not stack:
            raise RuntimeError("No pending publication in this clone")
        return mutate(stack, None, args)
    if args.command == "history" and (args.selector or "").startswith("stack:"):
        repo = args.repo or local_repo()
        if not repo:
            raise RuntimeError("Specify --repo OWNER/REPO")
        repo_id = api(f"repos/{repo}")["node_id"]
        return history.read(Stack(repo, repo_id, int(args.selector[6:]), "", []))
    stack, index = resolve(args.selector, args.repo)
    if args.command == "history":
        return history.read(stack)
    if args.command == "note":
        if not args.text.strip():
            raise ValueError("Provide nonempty note text")
        history.record(stack, stack, "note", note=args.text)
        return {"note": args.text}
    if args.command == "show":
        return show(stack, index)
    return mutate(stack, index, args)


def main():
    args = arguments()
    try:
        result = dispatch(args)
    except (RuntimeError, OSError, ValueError, subprocess.CalledProcessError, sqlite3.Error) as error:
        print(json.dumps({"error": str(error)}) if args.json else str(error), file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(result))
    elif args.command == "list":
        for key in ("published", "local"):
            print(key.title())
            for stack in result[key]:
                print(describe(stack))
        for error in result["errors"]:
            print(f"Discovery failed: {error}", file=sys.stderr)
    elif args.command == "show":
        print(describe(result))
    elif args.command == "history":
        for entry in result:
            print(json.dumps(entry))
    else:
        stack = result.pop("stack", None)
        for key, value in result.items():
            print(f"{key}: {json.dumps(value)}")
        if stack:
            print(describe(stack))
    return int(args.command == "list" and bool(result["errors"]))


if __name__ == "__main__":
    sys.exit(main())
