import json
import os
import re
import sys
import tempfile
import unittest
from contextlib import chdir
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from common import git
from discovery import inventory, resolve


def pull(number, branch, base="main", author="me", state="OPEN", stack=None, title=""):
    return {
        "number": number, "headRefName": branch, "baseRefName": base, "headRefOid": f"sha{number}",
        "author": {"login": author}, "state": state, "isDraft": False, "isCrossRepository": False,
        "repository": {"nameWithOwner": "team/app", "id": "RID"}, "title": title,
        "url": f"https://github.com/team/app/pull/{number}", "updatedAt": f"2026-01-{number:02}T00:00:00Z",
        "stack": {"id": stack} if stack else None, "reviewDecision": "APPROVED", "mergeQueueEntry": None,
        "commits": {"nodes": [{"commit": {"statusCheckRollup": {"state": "SUCCESS"}}}]},
    }


class DiscoveryTest(unittest.TestCase):
    def setUp(self):
        temp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(chdir(temp))
        git("init", "-q", "-b", "main")
        git("remote", "add", "origin", "git@github.com:team/app.git")
        self.pulls = [
            pull(1, "old", state="MERGED", stack="7"),
            pull(2, "base", stack="7", title="[ABC-12] First"),
            pull(5, "child", "base", "other", stack="7", title="ABC-12 next"),
            pull(3, "work/ABC-123-next", stack="8"),
            pull(4, "last", "work/ABC-123-next", stack="8"),
        ]
        self.pulls[2]["mergeQueueEntry"] = {"position": 3}
        self.api = self.enterContext(patch("discovery.api", side_effect=self.github))

    def github(self, path, method="GET", data=None):
        if path != "graphql":
            return {"node_id": path.split("/")[-1]}
        result = {"viewer": {"login": "me"}}
        query, variables = data["query"], data["variables"]
        if "ids" in variables:
            result["nodes"] = []
            for node in variables["ids"]:
                prs = [p for p in self.pulls if p["stack"] == {"id": node}]
                entries = [{"position": i, "pullRequest": p} for i, p in enumerate(prs, 1)]
                result["nodes"].append({"number": int(node), "baseRefName": "main",
                                        "size": len(entries), "entries": {"nodes": entries[::-1]}})
        elif number := re.search(r"pullRequest\(number:(\d+)", query):
            pr = next((p for p in self.pulls if p["number"] == int(number[1])), None)
            result["repository"] = {"pullRequest": pr}
        elif branch := re.search(r'headRefName:"(.+?)"', query):
            prs = [p for p in self.pulls if p["headRefName"] == branch[1]]
            result["repository"] = {"pullRequests": {"nodes": prs}}
        else:
            prs = [p for p in self.pulls if p["state"] == "OPEN"]
            if "source: viewer" in query:
                prs = [p for p in prs if p["author"]["login"] == "me"]
            start = variables["cursor"] or 0
            info = {"hasNextPage": len(prs) > start + 2, "endCursor": start + 2}
            result["source"] = {"id": "RID", "pullRequests": {"nodes": prs[start:start + 2], "pageInfo": info}}
        return {"data": result}

    def test_inventory(self):
        items = inventory("team/app", None)
        self.assertEqual(items["errors"], [])
        self.assertEqual([s.number for s in items["published"]], [7, 8])
        first, = inventory(None, 1)["published"]
        self.assertEqual([l.pr for l in first.layers], [1, 2, 5])
        self.assertEqual(inventory("elsewhere/app", None)["published"], [])
        self.pulls[1]["isCrossRepository"] = True
        items = inventory(None, None)
        self.assertEqual([s.number for s in items["published"]], [8])
        self.assertTrue(items["errors"])

    def test_selectors(self):
        stack, index = resolve("abc-12")
        self.assertIsNone(index)
        self.assertEqual((stack.number, stack.repo_id, stack.viewer), (7, "RID", "me"))
        self.assertEqual(resolve("stack:7"), (stack, None))
        self.assertEqual(resolve(self.pulls[2]["url"]), (stack, 2))
        self.assertEqual(resolve("pr:1"), (stack, 0))
        self.assertEqual(resolve("base"), (stack, 1))
        self.assertEqual(stack.layers[1].base, "main")
        child = stack.layers[2]
        self.assertEqual((child.author, child.checks, child.reviews, child.queued), ("other", "SUCCESS", "APPROVED", True))
        self.pulls[-1]["title"] = "Also ABC-12"
        with self.assertRaisesRegex(RuntimeError, "stack:7.*stack:8"):
            resolve("ABC-12")
        with self.assertRaises(RuntimeError):
            resolve("pr:999")

    def test_unlinked(self):
        self.pulls = [pull(1, "a"), pull(2, "b", "a", "other"), pull(3, "c", "b")]
        stack, index = resolve("pr:2")
        self.assertEqual((stack.number, index), (None, 1))
        self.assertEqual([l.branch for l in stack.layers], ["a", "b", "c"])
        self.pulls.append(pull(4, "fork", "b"))
        with self.assertRaises(RuntimeError):
            resolve("pr:2")
        self.pulls[-1]["isCrossRepository"] = True
        with self.assertRaises(RuntimeError):
            resolve("pr:4")
        self.assertEqual(resolve("b"), (stack, 1))
        self.pulls.append(pull(5, "a", "release"))
        with self.assertRaises(RuntimeError):
            resolve("pr:1")

    def test_worktree(self):
        git("-c", "user.name=Dev", "-c", "user.email=dev@example.com", "commit", "--allow-empty", "-qm", "root")
        git("worktree", "add", "-q", "-b", "tip", "linked")
        file = Path.cwd() / ".git/gh-stack"
        branches = [{"branch": "base", "pullRequest": {"number": 2}}, {"branch": "child", "base": "saved"},
                    {"branch": "tip"}]
        data = {"schemaVersion": 1, "repository": "github.com:team/app",
                "stacks": [{"trunk": {"branch": "main"}, "branches": branches}]}
        file.write_text(json.dumps(data))
        os.chdir("linked")
        stack, index = resolve(None)
        self.assertEqual((stack.number, index, stack.tracked), (7, 3, ("base", "child", "tip")))
        self.assertEqual(stack.layers[2].boundary, "saved")
        tip = stack.layers[-1]
        self.assertEqual((tip.path, tip.local, tip.base), (str(Path.cwd()), git("rev-parse", "HEAD"), "child"))
        local, = inventory(None, None)["local"]
        self.assertEqual(local.layers, [tip])
        self.pulls[1]["state"] = self.pulls[2]["state"] = "MERGED"
        self.assertEqual(resolve("stack:7")[0].layers[-1].base, "main")
        branches.reverse()
        file.write_text(json.dumps(data))
        stack, _ = resolve("pr:2")
        self.assertEqual(stack.tracked, ("tip", "child", "base"))
        self.assertEqual([l.pr for l in stack.layers], [1, 2, 5])
        branches[:] = [{"branch": "tip"}]
        file.write_text(json.dumps(data))
        self.assertEqual(resolve(None)[0].layers[0].base, "main")
        self.api.side_effect = RuntimeError("offline")
        result = inventory(None, None)
        self.assertEqual(result["errors"], ["offline"])
        self.assertEqual(result["local"][0].tracked, ("tip",))
