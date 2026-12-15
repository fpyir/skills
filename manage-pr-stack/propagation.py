import subprocess
import tempfile
from dataclasses import dataclass, replace
from pathlib import Path
from shlex import quote
from uuid import uuid4

from common import Layer, Stack, git, ref, run, worktrees


@dataclass(frozen=True)
class Replay:
    layer: Layer
    source: str
    old: str | None
    onto: str | None
    fork: str | None
    rewrite: bool


def _ancestor(base: str, head: str) -> bool:
    return not git("rev-list", "--max-count=1", base, "--not", head)


def _common(left: str, right: str) -> str:
    bases = git("merge-base", "--all", left, right).splitlines()
    if len(bases) != 1:
        raise RuntimeError(f"Ambiguous merge base between {left} and {right}")
    return bases[0]


def boundary(layer: Layer, parent: str, head: str) -> str:
    candidates = []
    if _ancestor(parent, head):
        candidates.append(parent)
    if layer.boundary and ref(layer.boundary + "^{commit}") and _ancestor(layer.boundary, head):
        candidates.append(layer.boundary)
    for prefix in ("refs/heads/", "refs/remotes/origin/"):
        name = prefix + layer.base
        if not ref(name):
            continue
        result = subprocess.run(
            ["git", "merge-base", "--fork-point", name, head], text=True, capture_output=True,
        )
        if result.returncode == 1:
            continue
        if result.returncode:
            raise RuntimeError(result.stderr.strip())
        candidates.append(result.stdout.strip())
    if not candidates:
        raise RuntimeError(f"Cannot determine the previous parent of {layer.branch}. Rebase it manually.")
    previous = candidates[0]
    for point in candidates[1:]:
        if point == previous:
            continue
        if _ancestor(previous, point):
            previous = point
        elif not _ancestor(point, previous):
            raise RuntimeError(f"Ambiguous previous parent of {layer.branch}")
    return previous


def atomic_push(heads: dict[str, str], leases: dict[str, str | None]) -> None:
    if heads:
        git("push", "--atomic", "--no-follow-tags",
            *(f"--force-with-lease=refs/heads/{name}:{leases[name] or ''}" for name in heads),
            "origin", *(f"{sha}:refs/heads/{name}" for name, sha in heads.items()))


def remote_heads(branches) -> dict[str, str]:
    if not branches:
        return {}
    lines = git("ls-remote", "--heads", "origin", *(f"refs/heads/{b}" for b in branches))
    return {name.removeprefix("refs/heads/"): sha for sha, name in (line.split() for line in lines.splitlines())}


def _fetch(names: set[str], preview: bool) -> dict[str, str]:
    if preview:
        heads = remote_heads(names)
        if any(not ref(sha + "^{commit}") for sha in heads.values()):
            raise RuntimeError("Remote commits missing locally. Run git fetch origin before preview.")
        return heads
    git("fetch", "--atomic", "--no-tags", "origin",
        *(f"+refs/heads/{name}:refs/remotes/origin/{name}" for name in names))
    return {name: git("rev-parse", f"refs/remotes/origin/{name}") for name in names}


def _source(layer: Layer) -> tuple[str, str | None]:
    local, remote = layer.local, layer.sha
    if not local:
        return remote, None
    if not remote or local == remote:
        return local, None
    fork = _common(local, remote)
    if fork == remote:
        return local, None
    if fork == local:
        return remote, None
    entries = git("reflog", "show", "--format=%H %gs", f"refs/heads/{layer.branch}").splitlines()
    head = local
    for entry, previous in zip(entries, entries[1:]):
        sha, _, action = entry.partition(" ")
        if action.startswith(("rebase (finish)", "rewritten during rebase")) and _ancestor(sha, head):
            head = previous.split()[0]
            if _ancestor(remote, head):
                return local, None
    return remote, fork


def _plan(stack: Stack, after: int | None, push: bool, preview: bool):
    parent = stack.layers[after] if after is not None else None
    if push and (not parent or parent.state != "OPEN"):
        raise RuntimeError("Push requires an open PR")
    if parent and parent.state not in ("OPEN", "MERGED"):
        raise RuntimeError("Update --after requires an open or merged parent")
    start = after or 0
    if parent and not push:
        start += 1
    layers = []
    paths = worktrees()
    deferred = []
    dirty = set()
    for i, layer in enumerate(stack.layers[start:], start):
        if layer.state == "MERGED":
            continue
        path = paths.get(layer.branch)
        if path and git("--no-optional-locks", "status", "--porcelain", cwd=path):
            if not layer.sha:
                deferred = [item.branch for item in stack.layers[i:]]
                break
            dirty.add(layer.branch)
        layers.append((i, replace(layer, path=path, local=ref(f"refs/heads/{layer.branch}"))))
    anchor = parent if parent and parent.state != "MERGED" else None
    expected = {layer.branch: layer.sha for _, layer in layers if layer.sha}
    if anchor:
        expected[anchor.branch] = anchor.sha
    names = set(expected) if anchor else {*expected, stack.trunk}
    fetched = _fetch(names, preview)
    for name, sha in expected.items():
        if fetched.get(name) != sha:
            raise RuntimeError(f"Remote {name} changed. Refresh the stack and replan.")
    base = anchor.branch if anchor else stack.trunk
    if base not in fetched:
        raise RuntimeError(f"Missing origin/{base}")
    projected = original = fetched[base]
    plan = []
    commits = {}
    pushes = []
    approval = {}
    for index, layer in layers:
        name = layer.branch
        local = layer.local
        if layer.state == "CLOSED" or not (local or layer.sha):
            raise RuntimeError(f"Missing or closed layer {name}")
        source, fork = _source(layer)
        old = onto = None
        if not (push and index == after):
            if layer.base != base:
                raise RuntimeError(f"Expected {name} to target {base}, found {layer.base}")
            onto = base
            prior = stack.layers[index - 1] if index else None
            if prior and prior.sha and not layer.boundary:
                layer = replace(layer, boundary=prior.sha)
            if base == stack.trunk and (not prior or not layer.boundary):
                layer = replace(layer, boundary=_common(original, source))
            old = boundary(layer, original, source)
            if fork:
                cutoff = boundary(layer, original, local)
                if _ancestor(fork, cutoff):
                    fork = cutoff
        if fork:
            for commit in git("cherry", source, local, fork).splitlines():
                if commit.startswith("+"):
                    break
                fork = commit[2:]
        rewrite = old != projected and onto is not None
        projected = None if rewrite or (fork and fork != local) else source
        if layer.sha and projected != layer.sha:
            if layer.queued:
                raise RuntimeError(f"Cannot rewrite queued branch {name}")
            pushes.append(name)
            if layer.author != stack.viewer:
                approval[name] = layer.author
            if local and local != layer.sha:
                exclude = [layer.sha]
                if fork or old:
                    exclude.append(fork or old)
                commits[name] = git("log", "--reverse", "--format=%H %s", local, "--not", *exclude).splitlines()
        plan.append(Replay(layer, source, old, onto, fork, rewrite))
        base, original = name, source
    result = {
        "branches": [step.layer.branch for step in plan], "commits": commits,
        "deferred": deferred, "pushes": pushes, "approval": approval,
        "rebases": [step.layer.branch for step in plan if step.rewrite or step.fork],
        "paths": {name: path for name, path in paths.items() if name in dirty or name in deferred},
    }
    return plan, fetched, result


_STASH = "refs/pr-stacks/stashes/"


def _stash(layer: Layer) -> str:
    marker = "pr-stack-" + uuid4().hex
    git("stash", "push", "--include-untracked", "-m", marker, cwd=layer.path)
    entries = git("stash", "list", "--format=%H %gs").splitlines()
    sha = next((entry.split()[0] for entry in entries if entry.endswith(marker)), None)
    if not sha:
        raise RuntimeError(f"Could not locate stash {marker} in {layer.path}")
    git("update-ref", _STASH + layer.branch, sha, "")
    return sha


def _changes(path: str, *revisions: str) -> list[str]:
    diff = git("diff", "--no-ext-diff", "--binary", "--no-renames", "--unified=0", *revisions, cwd=path)
    return [line for line in diff.splitlines() if not line.startswith(("index ", "@@ "))]


def _apply(branch: str, sha: str, path: str):
    if git("status", "--porcelain", cwd=path):
        raise RuntimeError("Checkout has local changes")
    git("stash", "apply", "--index", sha, cwd=path)
    if (_changes(path, "--cached") != _changes(path, sha + "^1", sha + "^2")
            or _changes(path) != _changes(path, sha + "^2", sha)):
        raise RuntimeError("Restored index or files differ from stash")
    with tempfile.TemporaryDirectory() as directory:
        isolated = ("env", f"GIT_INDEX_FILE={directory}/index", "git")
        run(*isolated, "read-tree", sha + "^3", cwd=path)
        run(*isolated, "diff", "--quiet", cwd=path)
    git("update-ref", "-d", _STASH + branch, sha)


def _restore(stashes: dict[str, str]) -> dict:
    paths = worktrees()
    failures = []
    for branch, sha in stashes.items():
        path = paths.get(branch)
        try:
            if not path:
                raise RuntimeError(f"Check out {branch} after finishing or aborting the rebase")
            _apply(branch, sha, path)
        except RuntimeError as error:
            pin = _STASH + branch
            failures.append(
                f"{branch} at {path}: {error}. Edits retained in {pin} ({sha}). "
                f"Run stack.py restore in a clean checkout or resolve and verify the edits, "
                f"then run git update-ref -d {quote(pin)} {sha}."
            )
    if failures:
        raise RuntimeError("\n".join(failures))
    return {"restored": list(stashes)}


def restore() -> dict:
    entries = git("for-each-ref", "--format=%(refname) %(objectname)", _STASH)
    return _restore({name.removeprefix(_STASH): sha for name, sha in (line.split() for line in entries.splitlines())})


class _Conflict(RuntimeError):
    pass


def _rebasing(path: str) -> bool:
    directory = Path(git("rev-parse", "--absolute-git-dir", cwd=path))
    return any((directory / mode).exists() for mode in ("rebase-merge", "rebase-apply"))


def _rebase(layer: Layer, onto: str, old: str) -> str:
    path = layer.path or tempfile.mkdtemp(prefix="stack-rebase-")
    if not layer.path:
        git("worktree", "add", "--quiet", path, layer.branch)
    try:
        git("-c", "rebase.updateRefs=false", "-c", "rebase.autoStash=false",
            "rebase", "--onto", onto, old, layer.branch, cwd=path)
    except RuntimeError as error:
        if not _rebasing(path):
            if not layer.path:
                git("worktree", "remove", path)
            raise
        cleanup = "" if layer.path else f" Then run git worktree remove {quote(path)}."
        raise _Conflict(
            f"{error}\nResolve {layer.branch} in {path}. Run git -C {quote(path)} rebase --continue "
            f"or git -C {quote(path)} rebase --abort.{cleanup} Then run stack.py restore and retry the update."
        ) from error
    if not layer.path:
        git("worktree", "remove", path)
    return git("rev-parse", f"refs/heads/{layer.branch}")


def _native(stack: Stack, after: int | None, heads: dict, descendants: list[Replay]) -> bool:
    if stack.tracked != tuple(layer.branch for layer in stack.layers):
        return False
    if any(layer.state == "MERGED" for layer in stack.layers):
        return False
    for step in descendants:
        if step.old != heads[step.onto] and _ancestor(heads[step.onto], step.old):
            return False
    if after is None:
        trunk = ref(f"refs/heads/{stack.trunk}")
        if trunk and not _ancestor(trunk, heads[stack.trunk]):
            return False
        args = ["--remote", "origin"]
    else:
        parent = stack.layers[after].branch
        if ref(f"refs/heads/{parent}") != heads[parent]:
            return False
        args = ["--upstack", "--no-trunk"]
    if git("status", "--porcelain"):
        return False
    try:
        run("gh", "stack", "rebase", descendants[0].layer.branch, *args)
    except RuntimeError as error:
        paths = {step.layer.path or str(Path.cwd()) for step in descendants}
        for path in paths:
            if _rebasing(path):
                raise _Conflict(
                    f"{error}\nResolve in {path}. Run gh stack rebase --continue or gh stack rebase --abort, "
                    "then stack.py restore and retry the update."
                ) from error
        raise
    return True


def _execute(stack: Stack, plan: list[Replay], after: int | None, push: bool, heads: dict, result: dict):
    leases = {step.layer.branch: step.layer.sha for step in plan}
    pushed = []
    for step in plan:
        layer = step.layer
        name = layer.branch
        heads[name] = step.source
        if step.fork:
            heads[name] = _rebase(layer, step.source, step.fork)
        elif layer.local != step.source:
            if layer.path:
                git("merge", "--ff-only", step.source, cwd=layer.path)
            else:
                git("update-ref", f"refs/heads/{name}", step.source, layer.local or "")
        if push and not step.onto and heads[name] != layer.sha:
            atomic_push({name: heads[name]}, leases)
            pushed.append(name)

    descendants = plan[1:] if push else plan
    if any(step.rewrite for step in descendants):
        native = not result["deferred"] and _native(stack, after, heads, descendants)
        for step in descendants:
            layer = step.layer
            if native:
                heads[layer.branch] = git("rev-parse", f"refs/heads/{layer.branch}")
            elif step.rewrite:
                heads[layer.branch] = _rebase(layer, heads[step.onto], step.old)
    bases = {step.layer.branch: heads[step.onto] for step in descendants}
    for branch, base in bases.items():
        if not _ancestor(base, heads[branch]):
            raise RuntimeError(f"{branch} is missing its parent {base}. Replan before pushing.")
    batch = {name: heads[name] for name in bases if leases[name] and heads[name] != leases[name]}
    if batch.keys() - set(result["pushes"]):
        raise RuntimeError("Rebase changed branches outside the proposed push. Refresh the stack and replan.")
    atomic_push(batch, leases)
    result["pushes"] = pushed + list(batch)
    result["heads"] = {name: heads[name] for name in leases}
    result["bases"] = bases


def update(stack: Stack, after: int | None, *, push: bool, preview: bool, allow_others: bool) -> dict:
    plan, heads, result = _plan(stack, after, push, preview)
    if preview:
        return result
    if result["approval"] and not allow_others:
        raise RuntimeError(f"Approval required for {result['approval']}. Use --allow-others once approved.")
    for step in plan:
        if ref(_STASH + step.layer.branch):
            raise RuntimeError(f"Pending edits on {step.layer.branch}. Run stack.py restore first.")
    changes_checkout = result["rebases"] or any(step.source != step.layer.local for step in plan)
    stashes = {}
    try:
        for step in plan:
            if changes_checkout and step.layer.branch in result["paths"]:
                stashes[step.layer.branch] = _stash(step.layer)
        _execute(stack, plan, after, push, heads, result)
    except _Conflict:
        raise
    except RuntimeError:
        _restore(stashes)
        raise
    try:
        _restore(stashes)
    except RuntimeError as error:
        if result["pushes"]:
            raise RuntimeError(f"Published {', '.join(result['pushes'])}. {error}") from error
        raise
    return result
