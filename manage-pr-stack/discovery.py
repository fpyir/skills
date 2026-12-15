import json
import re
from collections import Counter
from dataclasses import replace

from common import Layer, Stack, api, common_dir, git, ref, worktrees


def local_repo() -> str | None:
    if not common_dir() or "origin" not in git("remote").splitlines():
        return None
    url = git("remote", "get-url", "origin")
    match = re.fullmatch(r"(?:(?:https?|ssh|git)://)?(?:[^/@]+@)?github\.com[:/]"
                         r"([\w.-]+/[\w.-]+?)(?:\.git)?/?", url, re.I)
    return match[1] if match else None


def catalogue() -> list[Stack]:
    directory = common_dir()
    if not directory or not (path := directory / "gh-stack").exists():
        return []
    paths = worktrees()
    repo = local_repo() or ""
    stacks = []
    try:
        data = json.loads(path.read_text())
        if data["schemaVersion"] != 1:
            raise RuntimeError(f"Unsupported gh-stack catalogue in {path}")
        if data["repository"] and data["repository"].lower() != f"github.com:{repo}".lower():
            raise RuntimeError(f"{path} belongs to {data['repository']}, origin is {repo}")
        for item in data["stacks"] or []:
            trunk = parent = item["trunk"]["branch"]
            layers = []
            for entry in item["branches"]:
                branch = entry["branch"]
                pr = entry.get("pullRequest", {})
                state = "MERGED" if pr.get("merged") else "OPEN" if pr else "LOCAL"
                layers.append(Layer(branch, parent, pr.get("number"), state=state,
                                    boundary=entry.get("base"), path=paths.get(branch),
                                    local=ref(f"refs/heads/{branch}")))
                if state != "MERGED":
                    parent = branch
            names = tuple(layer.branch for layer in layers)
            stacks.append(Stack(repo, "", item.get("number"), trunk, layers, tracked=names))
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise RuntimeError(f"Cannot read {path}: {error}") from error
    return stacks


PR = """
    repository { id nameWithOwner }
    number title url state isDraft isCrossRepository author { login }
    baseRefName headRefName headRefOid updatedAt reviewDecision mergeQueueEntry { position }
    commits(last: 1) { nodes { commit { statusCheckRollup { state } } } }
"""


def graphql(query, **variables):
    reply = api("graphql", "POST", {"query": query, "variables": variables})
    if reply.get("errors"):
        raise RuntimeError(str(reply["errors"]))
    return reply["data"]


def repository(repo):
    owner, name = repo.split("/")
    return f"repository(owner:{json.dumps(owner)}, name:{json.dumps(name)})"


def _pulls(repo=None):
    fields = "repository { nameWithOwner }"
    source = "viewer"
    if repo:
        source = repository(repo)
        fields = PR
    pulls = []
    cursor = None
    while True:
        data = graphql(f"""
            query($cursor: String) {{
                viewer {{ login }}
                source: {source} {{
                    id
                    pullRequests(first:100, states:OPEN, after:$cursor) {{
                        pageInfo {{ hasNextPage endCursor }}
                        nodes {{ {fields} stack {{ id }} }}
                    }}
                }}
            }}
        """, cursor=cursor)
        page = data["source"]["pullRequests"]
        pulls.extend(page["nodes"])
        if not page["pageInfo"]["hasNextPage"]:
            return data["viewer"]["login"], data["source"]["id"], pulls
        cursor = page["pageInfo"]["endCursor"]


def _layer(pr):
    commits = pr["commits"]["nodes"]
    checks = commits[0]["commit"]["statusCheckRollup"] if commits else None
    return Layer(
        pr["headRefName"], pr["baseRefName"], pr["number"], pr["headRefOid"],
        (pr["author"] or {}).get("login", ""), pr["state"], bool(pr["mergeQueueEntry"]),
        pr["isDraft"], pr["title"], pr["url"], pr["updatedAt"],
        checks["state"] if checks else "", pr["reviewDecision"] or "",
    )


def _stacks(ids, errors=None):
    ids = list(dict.fromkeys(ids))
    for start in range(0, len(ids), 25):
        data = graphql(f"""
            query($ids:[ID!]!) {{
                viewer {{ login }}
                nodes(ids:$ids) {{
                    ... on PullRequestStack {{
                        number baseRefName size
                        entries(first:100) {{ nodes {{ position pullRequest {{ {PR} }} }} }}
                    }}
                }}
            }}
        """, ids=ids[start:start + 25])
        for node in data["nodes"]:
            if not node or not node["size"] or len(node["entries"]["nodes"]) != node["size"]:
                raise RuntimeError("GitHub returned an incomplete stack")
            entries = sorted(node["entries"]["nodes"], key=lambda e: e["position"])
            pulls = [entry["pullRequest"] for entry in entries]
            if not all(pulls):
                raise RuntimeError(f"Missing PR in stack:{node['number']}")
            if any(pr["isCrossRepository"] for pr in pulls):
                message = f"Cannot manage fork branches in stack:{node['number']}"
                if errors is None:
                    raise RuntimeError(message)
                errors.append(message)
                continue
            repo = pulls[0]["repository"]
            yield Stack(repo["nameWithOwner"], repo["id"], node["number"], node["baseRefName"],
                        [_layer(pr) for pr in pulls], data["viewer"]["login"])


def inventory(repo: str | None, limit: int | None) -> dict:
    published, local, errors = [], [], []
    try:
        _, _, pulls = _pulls()
        ids = [pr["stack"]["id"] for pr in pulls if pr["stack"]
               and (not repo or repo.lower() == pr["repository"]["nameWithOwner"].lower())]
        published.extend(_stacks(ids, errors))
    except RuntimeError as error:
        errors.append(str(error))
    published.sort(key=lambda s: max(layer.updated for layer in s.layers), reverse=True)
    try:
        for stack in catalogue():
            if repo and stack.repo.lower() != repo.lower():
                continue
            heads = {layer.branch: s.number for s in published if s.repo.lower() == stack.repo.lower()
                     for layer in s.layers}
            layers = [layer for layer in stack.layers if not layer.pr and layer.branch not in heads]
            if layers:
                number = next((heads[b] for b in stack.tracked if b in heads), stack.number)
                local.append(replace(stack, layers=layers, number=number))
    except RuntimeError as error:
        errors.append(str(error))
    return {"published": published[:limit], "local": local, "errors": errors}


def _chain(start, layers):
    chain = [start]
    while parents := [layer for layer in layers if layer.branch == chain[0].base]:
        if len(parents) != 1 or parents[0] in chain:
            raise RuntimeError(f"Ambiguous parent of pr:{chain[0].pr}")
        chain.insert(0, parents[0])
    while children := [layer for layer in layers if layer.base == chain[-1].branch]:
        if len(children) != 1 or children[0] in chain:
            choices = ", ".join(f"pr:{layer.pr}" for layer in children)
            raise RuntimeError(f"Ambiguous children of pr:{chain[-1].pr}: {choices}")
        chain.append(children[0])
    return chain


def _candidates(repo, selector, matches, local, ticket):
    if selector.startswith("stack:"):
        node = api(f"repos/{repo}/stacks/{selector[6:]}")
        return list(_stacks([node["node_id"]]))
    if selector.startswith("pr:"):
        pr = graphql(f"""{{
            {repository(repo)} {{
                pullRequest(number:{selector[3:]}) {{ stack {{ id }} isCrossRepository }}
            }}
        }}""")["repository"]["pullRequest"]
        if pr is None:
            raise RuntimeError(f"No {selector} in {repo}")
        if pr["isCrossRepository"]:
            raise RuntimeError(f"Cannot manage fork branch for {selector}")
        if pr["stack"]:
            return list(_stacks([pr["stack"]["id"]]))
    if not repo:
        return []
    viewer, repo_id, pulls = _pulls(repo)
    heads = {name for stack in local if any(map(matches, stack.layers)) for name in stack.tracked}
    ids, independent, targets = [], [], []
    for pr in pulls:
        layer = _layer(pr)
        selected = matches(layer) or layer.branch in heads
        if pr["isCrossRepository"]:
            if selected:
                raise RuntimeError(f"Cannot manage fork branch for pr:{layer.pr}")
        elif pr["stack"]:
            if selected or ticket:
                ids.append(pr["stack"]["id"])
        else:
            independent.append(layer)
            if selected:
                targets.append(layer)
    candidates = list(_stacks(ids))
    counts = Counter(p["headRefName"] for p in pulls if not p["isCrossRepository"])
    for target in targets:
        if not any(target in s.layers for s in candidates):
            layers = _chain(target, independent)
            for layer in layers:
                if counts[layer.branch] > 1:
                    raise RuntimeError(f"Multiple open PRs use {layer.branch}")
            candidates.append(Stack(repo, repo_id, None, layers[0].base, layers, viewer))
    return candidates


def _attach(stack, saved):
    published = [l for l in stack.layers if l.state != "MERGED" or l.branch in saved.tracked]
    names = tuple(layer.branch for layer in published)
    if names != saved.tracked[:len(names)]:
        return replace(stack, tracked=saved.tracked)
    suffix = saved.layers[len(published):]
    if (stack.trunk != saved.trunk or saved.number and stack.number != saved.number
            or any(b.pr and a.pr != b.pr for a, b in zip(published, saved.layers))
            or any(layer.pr for layer in suffix)):
        raise RuntimeError(f"Tracking differs: {saved.trunk} {saved.tracked}, GitHub: {stack.trunk} {names}")
    boundaries = {layer.branch: layer.boundary for layer in saved.layers}
    layers = [replace(layer, boundary=boundaries.get(layer.branch)) for layer in stack.layers]
    parent = next((l.branch for l in reversed(layers) if l.state != "MERGED"), stack.trunk)
    for layer in suffix:
        existing = graphql(f"""{{
            {repository(stack.repo)} {{
                pullRequests(first:1,states:OPEN,headRefName:{json.dumps(layer.branch)}) {{
                    nodes {{ number }}
                }}
            }}
        }}""")["repository"]["pullRequests"]["nodes"]
        if existing:
            raise RuntimeError(f"{layer.branch} already has pr:{existing[0]['number']} outside stack")
        layers.append(replace(layer, base=parent))
        parent = layer.branch
    return replace(stack, layers=layers, tracked=saved.tracked)


def resolve(selector: str | None, repo: str | None = None) -> tuple[Stack, int | None]:
    origin = local_repo()
    ticket = None
    if selector is None:
        selector = git("branch", "--show-current")
        if not selector:
            raise RuntimeError("Specify a selector with a detached HEAD")
    elif re.fullmatch("[a-z][a-z0-9]*-[0-9]+", selector, re.I):
        ticket = re.compile(rf"(?<![a-z0-9]){selector}(?![a-z0-9])", re.I)
    elif url := re.fullmatch(r"https://github\.com/([\w.-]+/[\w.-]+)/pull/(\d+)(?:[/?#].*)?", selector):
        if repo and repo.lower() != url[1].lower():
            raise RuntimeError(f"{selector} is outside {repo}")
        repo, selector = url[1], f"pr:{url[2]}"
    repo = repo or origin
    if repo and not re.fullmatch(r"[\w.-]+/[\w.-]+", repo):
        raise RuntimeError("Use --repo OWNER/NAME")
    if selector.startswith(("pr:", "stack:")) and (not repo or not re.fullmatch(r"(pr|stack):\d+", selector)):
        raise RuntimeError("Specify --repo OWNER/NAME and a pr:N or stack:N selector")

    def matches(layer):
        if ticket:
            return ticket.search(f"{layer.branch} {layer.title}")
        return layer.branch == selector or selector == f"pr:{layer.pr}"

    here = (repo or "").lower() == (origin or "").lower()
    local = catalogue() if here else []
    if not repo and not local:
        result = inventory(None, None)
        if result["errors"]:
            raise RuntimeError("; ".join(result["errors"]))
        candidates = result["published"]
    else:
        candidates = _candidates(repo, selector, matches, local, ticket)
    choices = []
    for stack in candidates:
        names = {layer.branch for layer in stack.layers}
        for saved in local:
            if names.intersection(saved.tracked) or stack.number and stack.number == saved.number:
                stack = _attach(stack, saved)
                local.remove(saved)
                break
        indices = [i for i, layer in enumerate(stack.layers) if matches(layer)]
        if indices or selector == f"stack:{stack.number}" or selector in stack.tracked:
            choices.append((stack, indices[0] if len(indices) == 1 else None))
    for stack in local:
        indices = [i for i, layer in enumerate(stack.layers) if matches(layer)]
        if indices:
            if any(layer.pr for layer in stack.layers):
                raise RuntimeError(f"No live stack found for {stack.tracked}")
            choices.append((stack, indices[0] if len(indices) == 1 else None))
    if not choices:
        raise RuntimeError(f"No stack or PR found for {selector}")
    if len(choices) > 1:
        options = []
        for stack, _ in choices:
            label = f"stack:{stack.number}" if stack.number else stack.layers[0].branch
            prs = " ".join(f"pr:{l.pr}" for l in stack.layers if l.pr and matches(l))
            options.append(f"{stack.repo} {label} {prs}")
        raise RuntimeError(f"Multiple matches for {selector}: " + ", ".join(options))
    stack, index = choices[0]
    if here and repo:
        paths = worktrees()
        layers = [replace(layer, path=paths.get(layer.branch), local=ref(f"refs/heads/{layer.branch}"))
                  for layer in stack.layers]
        stack = replace(stack, layers=layers)
    return stack, index
