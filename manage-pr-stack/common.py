import json
import subprocess
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Layer:
    branch: str
    base: str
    pr: int | None = None
    sha: str | None = None
    author: str = ""
    state: str = "LOCAL"
    queued: bool = False
    draft: bool = False
    title: str = ""
    url: str = ""
    updated: str = ""
    checks: str = ""
    reviews: str = ""
    boundary: str | None = None
    path: str | None = None
    local: str | None = None


@dataclass(frozen=True)
class Stack:
    repo: str
    repo_id: str
    number: int | None
    trunk: str
    layers: list[Layer]
    viewer: str = ""
    tracked: tuple[str, ...] = ()
    host: str = "github.com"


def run(*args: str, cwd=None, input=None) -> str:
    result = subprocess.run(args, cwd=cwd, input=input, capture_output=True, text=True)
    if result.returncode:
        raise RuntimeError((result.stderr or result.stdout).strip() or f"{args[0]} exited {result.returncode}")
    return result.stdout.rstrip("\n")


def git(*args: str, cwd=None) -> str:
    return run("git", *args, cwd=cwd)


def ref(name: str) -> str | None:
    result = subprocess.run(
        ["git", "rev-parse", "--verify", "--quiet", "--end-of-options", name],
        stdout=subprocess.PIPE, text=True,
    )
    if result.returncode == 1:
        return None
    result.check_returncode()
    return result.stdout.strip()


def common_dir() -> Path | None:
    result = subprocess.run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
                            capture_output=True, text=True)
    if result.returncode:
        return None
    return Path(result.stdout.strip()).resolve()


def worktrees() -> dict[str, str]:
    paths = {}
    for item in git("worktree", "list", "--porcelain", "-z").split("\0"):
        if item.startswith("worktree "):
            path = item.removeprefix("worktree ")
        if item.startswith("branch refs/heads/"):
            paths[item.removeprefix("branch refs/heads/")] = path
    return paths


def api(path: str, method="GET", data=None):
    args = ["gh", "api", path, "--method", method]
    if data is not None:
        args.extend(["--input", "-"])
    result = run(*args, input=json.dumps(data) if data is not None else None)
    return json.loads(result) if result else None
