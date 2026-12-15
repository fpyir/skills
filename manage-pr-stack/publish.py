import json
from argparse import Namespace
from contextlib import contextmanager
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import NamedTuple
from urllib.parse import urlencode

from common import Layer, Stack, api, git, ref, run, worktrees
from discovery import catalogue, graphql, repository
from propagation import atomic_push, boundary, remote_heads


class Span(NamedTuple):
    parent: str
    head: str


@dataclass(frozen=True)
class Target:
    branch: str
    base: str
    local: str | None
    sha: str | None
    lease: str | None
    pr: int | None
    create: dict | None


PENDING = "refs/pr-stacks/publish/plan"


def _save(stack: Stack, targets: list[Target], intent: str):
    data = {"stack": asdict(stack), "targets": [asdict(t) for t in targets], "intent": intent}
    blob = run("git", "hash-object", "-w", "--stdin", input=json.dumps(data))
    pins = [f"create {PENDING} {blob}"]
    pins.extend(f"create refs/pr-stacks/publish/{blob}/{i} {t.sha}" for i, t in enumerate(targets))
    run("git", "update-ref", "--stdin", input="\n".join(pins) + "\n")


def _load() -> tuple[Stack, list[Target], str]:
    data = json.loads(git("cat-file", "blob", PENDING))
    stack = data["stack"]
    stack["layers"] = [Layer(**l) for l in stack["layers"]]
    stack["tracked"] = tuple(stack["tracked"])
    return Stack(**stack), [Target(**t) for t in data["targets"]], data["intent"]


def pending() -> Stack | None:
    return _load()[0] if ref(PENDING) else None


def finish():
    blob = ref(PENDING)
    if blob:
        pins = git("for-each-ref", "--format=delete %(refname) %(objectname)", f"refs/pr-stacks/publish/{blob}")
        run("git", "update-ref", "--stdin", input=f"{pins}\ndelete {PENDING} {blob}\n")


@contextmanager
def _checkout(head: str):
    with TemporaryDirectory() as root:
        path = str(Path(root) / "replay")
        git("worktree", "add", "--detach", path, head)
        try:
            yield path
        finally:
            git("worktree", "remove", "--force", path)


def _select(layers: list[Layer], selector: str) -> str:
    for layer in layers:
        if selector == layer.branch or (layer.pr and selector == f"pr:{layer.pr}"):
            return layer.branch
    raise RuntimeError(f"Unknown active layer {selector}")


def _plan(stack: Stack, index: int | None, args: Namespace) -> list[Target]:
    active = [l for l in stack.layers if l.state != "MERGED"]
    if not active or any(l.state == "CLOSED" for l in active):
        raise RuntimeError("Select a stack of open or local layers")
    metadata = getattr(args, "metadata", {})
    if args.command == "publish" and not metadata:
        if stack.number or sum(bool(l.pr) for l in active) < 2:
            raise RuntimeError("Provide --metadata for the branches to publish")
        return [Target(l.branch, l.base, l.local, l.sha or l.local, l.sha, l.pr, None) for l in active]
    if args.command in ("insert", "split", "fold"):
        if index is None or stack.layers[index] not in active:
            raise RuntimeError("Select one active layer")
        selected = stack.layers[index].branch
    parent = ref(f"refs/remotes/origin/{stack.trunk}") or ref(f"refs/heads/{stack.trunk}")
    if not parent:
        raise RuntimeError(f"Fetch {stack.trunk} before planning")
    spans = {}
    local = {}
    prs = {}
    for layer in active:
        name = layer.branch
        local[name] = ref(f"refs/heads/{name}")
        head = local[name] or layer.sha
        if not head or not ref(f"{head}^{{commit}}"):
            raise RuntimeError(f"Fetch {name} before planning")
        if layer.pr:
            prs[name] = layer.pr
            if head != layer.sha:
                common = git("merge-base", head, layer.sha)
                if common == head:
                    head = layer.sha
                elif common != layer.sha:
                    raise RuntimeError(f"Reconcile both histories of {name} before publishing")
        if not spans and not layer.boundary:
            layer = replace(layer, boundary=git("merge-base", parent, head))
        start = boundary(layer, parent, head)
        spans[name] = [Span(start, head)]
        parent = head

    order = list(spans)
    trunk = spans[order[0]][0].parent
    if args.command == "reorder":
        order = [_select(active, item) for item in args.order]
        if sorted(order) != sorted(spans):
            raise RuntimeError("Provide every active layer exactly once")
    if args.command == "fold":
        into = _select(active, args.into)
        if into == selected or (selected in prs and into not in prs):
            raise RuntimeError("Fold a published PR into a different published PR")
        spans[into] = [spans[name][0] for name in order if name in (selected, into)]
        order.remove(selected)
    if args.command in ("insert", "split"):
        name = args.branch
        if git("check-ref-format", "--branch", name) != name:
            raise RuntimeError("Use a literal branch name")
        if name == stack.trunk or name in stack.tracked or name in spans:
            raise RuntimeError(f"Branch {name} is already part of the stack")
        local[name] = ref(f"refs/heads/{name}")
        start, end = spans[selected][0]
        pos = order.index(selected)
        if args.command == "split":
            cut = ref(f"{args.cut}^{{commit}}")
            if not cut or cut in (start, end) or local[name] not in (None, cut):
                raise RuntimeError("Choose a cut inside the layer and a new branch or a branch at the cut")
            git("merge-base", "--is-ancestor", start, cut)
            git("merge-base", "--is-ancestor", cut, end)
            spans[name] = [Span(start, cut)]
            spans[selected] = [Span(cut, end)]
            order.insert(pos, name)
        else:
            head = local[name] or end
            git("merge-base", "--is-ancestor", end, head)
            spans[name] = [Span(end, head)]
            order.insert(pos + 1, name)

    if set(metadata) - (set(order) - set(prs)):
        raise RuntimeError("Supply metadata only for new PR branches in the final order")
    published = [name for name in order if name in prs or name in metadata]
    if published != order[:len(published)]:
        raise RuntimeError("Provide --metadata for local branches below published PRs")
    leases = remote_heads(published)
    for layer in active:
        if layer.pr and layer.branch in order and leases.get(layer.branch) != layer.sha:
            raise RuntimeError(f"Remote head changed for {layer.branch}. Fetch and replan")
    targets = []
    base, parent = stack.trunk, trunk
    for name in order:
        lease = leases.get(name)
        if name in metadata and lease:
            git("merge-base", "--is-ancestor", lease, spans[name][-1].head)
        before = parent
        for start, end in spans[name]:
            if start == end:
                continue
            if start == parent:
                parent = end
            elif args.preview:
                parent = None
            else:
                with _checkout(parent) as path:
                    git("rebase", "--no-update-refs", "--onto", parent, start, end, cwd=path)
                    parent = git("rev-parse", "HEAD", cwd=path)
        if name in published and parent and parent == before:
            raise RuntimeError(f"Cannot publish an empty PR for {name}")
        targets.append(Target(name, base, local[name], parent, lease, prs.get(name), metadata.get(name)))
        base = name
    return targets


def _check_local(stack: Stack, targets: list[Target]):
    paths = worktrees()
    order = tuple(t.branch for t in targets)
    names = set(order).union(l.branch for l in stack.layers if l.state != "MERGED")
    for branch in names.intersection(paths):
        if git("--no-optional-locks", "status", "--porcelain", cwd=paths[branch]):
            raise RuntimeError(f"Clean {paths[branch]} before restructuring the stack")
    for t in targets:
        current = ref(f"refs/heads/{t.branch}")
        if current != t.local and current != t.sha:
            raise RuntimeError(f"Local branch {t.branch} moved during publication")
    tracked = [s for s in catalogue() if set(s.tracked).intersection((*stack.tracked, *order))]
    if len(tracked) > 1 or (tracked and tracked[0].tracked not in (order, stack.tracked)):
        raise RuntimeError("Local stack membership changed during publication")
    return paths, order, tracked[0] if tracked else None


def _adopt(stack: Stack, targets: list[Target]):
    paths, order, tracked = _check_local(stack, targets)
    for t in targets:
        if ref(f"refs/heads/{t.branch}") == t.sha:
            continue
        if t.branch in paths:
            git("reset", "--keep", t.sha, cwd=paths[t.branch])
        else:
            git("update-ref", f"refs/heads/{t.branch}", t.sha, t.local or "")
    if tracked and tracked.tracked == order and all(l.pr == t.pr for l, t in zip(tracked.layers, targets)):
        return
    with _checkout(targets[0].sha) as path:
        if tracked:
            owner = next((paths[b] for b in tracked.tracked if b in paths), None)
            if not owner:
                git("switch", tracked.tracked[0], cwd=path)
            run("gh", "stack", "unstack", "--local", cwd=owner or path)
        tip = order[-1]
        if tip not in paths:
            git("switch", tip, cwd=path)
        run("gh", "stack", "init", "--base", stack.trunk, *order, cwd=paths.get(tip, path))


def _members(stack: dict) -> list[int]:
    return [pr["number"] for pr in stack["pull_requests"] if not pr["merged_at"]]


def _fold_source(repo: str, layer: Layer, temporary: dict[int, str]) -> dict:
    source = api(f"repos/{repo}/pulls/{layer.pr}")
    if (source["head"]["sha"] != layer.sha or source["base"]["ref"] not in (layer.base, temporary.get(layer.pr))
            or source["head"]["ref"] != layer.branch or source["merged_at"]):
        raise RuntimeError(f"Fold source PR #{layer.pr} changed")
    return source


def _read_pr(repo: str, t: Target) -> dict | None:
    if t.pr:
        pr = api(f"repos/{repo}/pulls/{t.pr}")
    else:
        query = urlencode({"state": "open", "head": f"{repo.split('/')[0]}:{t.branch}"})
        matches = api(f"repos/{repo}/pulls?{query}")
        if not matches:
            return None
        if len(matches) != 1 or matches[0]["base"]["ref"] != t.base:
            raise RuntimeError(f"Unexpected open PRs for {t.branch}")
        pr = matches[0]
    if (pr["state"] != "open" or pr["head"]["ref"] != t.branch
            or not pr["head"]["repo"] or pr["head"]["repo"]["full_name"].lower() != repo.lower()):
        raise RuntimeError(f"PR #{pr['number']} no longer matches {repo}:{t.branch}")
    return pr


def _upsert(repo: str, t: Target, pr: dict | None) -> int:
    pulls = f"repos/{repo}/pulls"
    if not pr:
        fields = {key: t.create[key] for key in ("title", "body", "draft")}
        pr = api(pulls, "POST", {"head": t.branch, "base": t.base, **fields})
    number = pr["number"]
    if pr["base"]["ref"] != t.base:
        api(f"{pulls}/{number}", "PATCH", {"base": t.base})
    if t.create:
        labels = set(t.create["labels"]) - {item["name"] for item in pr["labels"]}
        assignee = t.create["assignee"]
        if assignee == "@me":
            assignee = api("user")["login"]
        issue = f"repos/{repo}/issues/{number}"
        if labels:
            api(f"{issue}/labels", "POST", {"labels": sorted(labels)})
        if assignee and assignee not in {a["login"] for a in pr["assignees"]}:
            api(f"{issue}/assignees", "POST", {"assignees": [assignee]})
    return number


def _membership(repo: str, numbers: list[int], rewriting: set[int]) -> set[int]:
    if not numbers:
        return set()
    fields = "stack { number } mergeQueueEntry { position }"
    entries = " ".join(f"pr{n}:pullRequest(number:{n}) {{ {fields} }}" for n in numbers)
    result = graphql(f"{{{repository(repo)} {{ {entries} }}}}")["repository"]
    memberships = set()
    for n in numbers:
        pr = result[f"pr{n}"]
        if not pr or pr["mergeQueueEntry"] and n in rewriting:
            raise RuntimeError(f"PR #{n} is missing or queued")
        if pr["stack"]:
            memberships.add(pr["stack"]["number"])
    return memberships


def _execute(stack: Stack, targets: list[Target], intent: str, args: Namespace) -> dict:
    original = [l for l in stack.layers if l.state != "MERGED"]
    old = [l.pr for l in original if l.pr]
    published = [t for t in targets if t.pr is not None or t.create is not None]
    keep = [t.pr for t in published]
    sources = [l for l in original if l.pr and l.pr not in keep]
    close = [l.pr for l in sources]
    recreate = stack.number and old != keep[:len(old)]
    branches = [t.branch for t in targets]
    pushes = [t.branch for t in published if not t.lease or t.sha != t.lease]
    position = {branch: i for i, branch in enumerate(branches)}
    temporary = {
        l.pr: stack.trunk for l in original if l.pr and l.base in pushes
        and (l.pr in close or position[l.base] > position[l.branch])
    }
    affected = set(pushes) | ({l.branch for l in original} if recreate or not stack.number else set())
    approval = {l.branch: l.author for l in original if l.pr and l.author != stack.viewer and l.branch in affected}
    if any(l.queued and l.branch in affected for l in original):
        raise RuntimeError("Cannot rewrite a queued PR")
    result = {
        "intent": intent, "branches": branches, "tip": branches[-1], "number": stack.number, "pushes": pushes,
        "replace": stack.number if recreate else None, "close": close, "approval": approval,
        "temporary_bases": temporary,
        "before": [{"branch": l.branch, "base": l.base, "pr": l.pr, "sha": l.sha or l.local} for l in original],
        "after": [asdict(t) for t in targets],
    }
    link = intent == "publish" and not any(t.create for t in targets)
    if not link:
        _check_local(stack, targets)
    if args.preview:
        return result
    if approval and not args.allow_others:
        raise RuntimeError(f"Get permission for {approval} and use --allow-others")
    repo = f"repos/{stack.repo}"
    live = remote_heads([t.branch for t in published])
    for t in published:
        if live.get(t.branch) not in (t.lease, t.sha):
            raise RuntimeError(f"Remote branch {t.branch} changed during publication")
    prs = [_read_pr(stack.repo, t) for t in published]
    known = {l.pr: _fold_source(stack.repo, l, temporary) for l in sources}
    bases = {l.pr: l.base for l in original}
    for t, pr in zip(published, prs):
        if not pr:
            continue
        known[pr["number"]] = pr
        valid = (bases.get(t.pr), t.base, temporary.get(t.pr))
        if pr["head"]["sha"] != live.get(t.branch) or pr["base"]["ref"] not in valid:
            raise RuntimeError(f"PR #{pr['number']} has an unexpected base or head")
    numbers = [p["number"] if p else None for p in prs]
    rewriting = {l.pr for l in original if l.branch in affected}
    memberships = _membership(stack.repo, [n for n in numbers if n] + close, rewriting)
    if len(memberships) > 1:
        raise RuntimeError(f"Unexpected stacks {memberships}")
    number = next(iter(memberships), None)
    members = _members(api(f"{repo}/stacks/{number}")) if number else []
    original_stack = number == stack.number and members == old
    complete = members == numbers and (number != stack.number or not recreate)
    if number and not (original_stack or complete):
        raise RuntimeError(f"Locked or unexpected PRs in stack {number}: {members}")
    if args.command != "resume":
        _save(stack, targets, intent)
    result["operation_id"] = ref(PENDING)
    if number and recreate and members != numbers:
        remaining = api(f"{repo}/stacks/{number}/unstack", "POST")
        if remaining and _members(remaining):
            raise RuntimeError(f"Locked PRs remain in stack {number}: {_members(remaining)}")
        members, number = [], None

    heads = {t.branch: t.sha for t in published if live.get(t.branch) != t.sha}
    for n, base in temporary.items():
        pr = known[n]
        if bases[n] in heads and pr["state"] == "open" and pr["base"]["ref"] == bases[n]:
            api(f"{repo}/pulls/{n}", "PATCH", {"base": base})
            pr["base"]["ref"] = base
    if heads:
        atomic_push(heads, {t.branch: t.lease for t in published})
    numbers = [_upsert(stack.repo, t, p) for t, p in zip(published, prs)]
    if len(numbers) > 1 and numbers != members:
        route = f"{repo}/stacks/{number}/add" if number else f"{repo}/stacks"
        number = api(route, "POST", {"pull_requests": numbers[len(members):]})["number"]
    if number and _members(api(f"{repo}/stacks/{number}")) != numbers:
        raise RuntimeError(f"Stack {number} does not match the intended order")
    for i, n in enumerate(numbers):
        t = targets[i] = replace(targets[i], pr=n)
        pr = _read_pr(stack.repo, t)
        if pr["head"]["sha"] != t.sha or pr["base"]["ref"] != t.base:
            raise RuntimeError(f"Unexpected base or head for PR #{n}")
    for layer in sources:
        if _fold_source(stack.repo, layer, temporary)["state"] == "open":
            api(f"{repo}/pulls/{layer.pr}", "PATCH", {"state": "closed"})
    if not link:
        _adopt(stack, targets)
    result.update(number=number, after=[asdict(t) for t in targets])
    return result


def publish(stack: Stack, index: int | None, args: Namespace) -> dict:
    return _execute(stack, _plan(stack, index, args), args.command, args)


def resume(args: Namespace) -> dict:
    return _execute(*_load(), args)
