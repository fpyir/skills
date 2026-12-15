import json
import re
import sys
import unittest
from argparse import Namespace
from contextlib import chdir
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import parse_qs

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import publish
from common import Layer, Stack, git, ref, run
from discovery import catalogue


class Publication(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(chdir(self.root))
        self.origin = self.root / "remote"
        git("init", "--bare", "-b", "main", str(self.origin))
        git("init", "-b", "main", "client")
        self.enterContext(chdir(self.root / "client"))
        git("config", "user.name", "Tester")
        git("config", "user.email", "test@example.invalid")
        git("config", "commit.gpgsign", "false")
        git("config", "rebase.updateRefs", "true")
        git("remote", "add", "origin", str(self.origin))
        self.commit("base")
        self.order = ["one", "two", "three"]
        for branch in self.order:
            git("switch", "-c", branch)
            self.commit(branch)
            if branch == "two":
                self.commit("extra")
        self.pulls = {}
        self.members = []
        self.number = 7
        self.locked = []
        self.queued = []
        self.interrupt = None
        self.auto_merge = None
        self.writes = []
        self.enterContext(patch.object(publish, "api", self.api))
        self.enterContext(patch("discovery.api", self.api))
        self.enterContext(patch.object(publish, "run", self.cli))

    def commit(self, name):
        Path(name).write_text(name)
        git("add", name)
        git("commit", "-m", name)
        return ref("HEAD")

    def track(self, order):
        names = {pr["head"]["ref"]: n for n, pr in self.pulls.items() if pr["state"] == "open"}
        branches = []
        parent = "main"
        for name in order:
            item = {"branch": name, "base": ref(parent)}
            if name in names:
                item["pullRequest"] = {"number": names[name]}
            branches.append(item)
            parent = name
        stack = {"trunk": {"branch": "main"}, "branches": branches}
        data = {"schemaVersion": 1, "repository": "", "stacks": [stack] if order else []}
        Path(".git/gh-stack").write_text(json.dumps(data))

    def cli(self, *args, **kwargs):
        if args[0] == "git":
            return run(*args, **kwargs)
        if args == ("gh", "stack", "unstack", "--local"):
            self.assertIn(git("branch", "--show-current", cwd=kwargs["cwd"]), catalogue()[0].tracked)
            self.track([])
        else:
            self.assertEqual(args[:5], ("gh", "stack", "init", "--base", "main"))
            self.assertEqual(git("branch", "--show-current", cwd=kwargs["cwd"]), args[-1])
            self.assertFalse(catalogue())
            self.track(args[5:])

    def remote(self, branch):
        return git("rev-parse", f"refs/heads/{branch}", cwd=self.origin)

    def create(self, head, base, **fields):
        n = len(self.pulls) + 1
        self.pulls[n] = {
            "number": n, "head": {"ref": head, "repo": {"full_name": "test/project"}},
            "state": "open", "merged_at": None, "labels": [], "assignees": [], "base": {"ref": base}, **fields,
        }
        return self.pulls[n]

    def stack(self, published):
        git("push", "origin", "main", *self.order[:published])
        layers = []
        parent = "main"
        for i, branch in enumerate(self.order):
            pr = self.create(branch, parent)["number"] if i < published else None
            layers.append(Layer(branch, parent, pr, ref(branch) if pr else None, "me", "OPEN" if pr else "LOCAL",
                                local=ref(branch), boundary=ref(parent)))
            parent = branch
        self.members = list(self.pulls) if published > 1 else []
        self.track(self.order)
        return Stack("test/project", "R", self.number if self.members else None, "main", layers, "me", tuple(self.order))

    def api(self, route, method="GET", data=None):
        if route == "graphql":
            rows = {}
            for n in map(int, re.findall(r"pullRequest\(number:(\d+)\)", data["query"])):
                stack = {"number": self.number} if n in self.members else None
                rows[f"pr{n}"] = {"stack": stack, "mergeQueueEntry": {"position": 1} if n in self.queued else None}
            return {"data": {"repository": rows}}
        path, _, query = route.removeprefix("repos/test/project/").partition("?")
        parts = path.split("/")
        if self.auto_merge and path == f"pulls/{self.auto_merge}":
            watched = self.pulls[self.auto_merge]
            head = self.remote(watched["head"]["ref"])
            if git("merge-base", head, watched["base"]["ref"], cwd=self.origin) == head:
                watched.update(state="closed", merged_at="2026-01-01T00:00:00Z")
        if method == "GET":
            if path == "pulls":
                name = parse_qs(query)["head"][0].split(":")[1]
                return [self.api(f"pulls/{n}") for n, pr in self.pulls.items()
                        if pr["head"]["ref"] == name and pr["state"] == "open"]
            if parts[0] == "pulls":
                pr = self.pulls[int(parts[1])]
                pr["head"]["sha"] = self.remote(pr["head"]["ref"])
                return pr
            self.assertEqual(path, f"stacks/{self.number}")
            return {"number": self.number, "pull_requests": [self.pulls[n] for n in self.members]}
        self.writes.append(path)
        result = None
        if path == "pulls":
            result = self.create(**data)
        elif parts[0] == "pulls":
            result = self.pulls[int(parts[1])]
            if "base" in data:
                result["base"]["ref"] = data["base"]
            else:
                result.update(data)
        elif parts[0] == "issues":
            field = parts[-1]
            key = "name" if field == "labels" else "login"
            self.pulls[int(parts[1])][field].extend({key: value} for value in data[field])
        elif path.endswith("/unstack"):
            self.members = self.locked.copy()
            if self.members:
                result = self.api(f"stacks/{self.number}")
        else:
            if path == "stacks":
                self.assertFalse(self.members)
                self.number += 1
            else:
                self.assertEqual(path, f"stacks/{self.number}/add")
            self.members.extend(data["pull_requests"])
            result = self.api(f"stacks/{self.number}")
        if path == self.interrupt:
            raise RuntimeError("Lost response")
        return result

    def metadata(self, *names):
        return {b: {"title": b.title(), "body": f"Describe {b}", "draft": b == "two",
                    "labels": ["feature"], "assignee": "me"} for b in names}

    def apply(self, stack, command, index=None, preview=False, allow_others=False, **kwargs):
        args = Namespace(command=command, preview=preview, allow_others=allow_others, **kwargs)
        result = publish.resume(args) if command == "resume" else publish.publish(stack, index, args)
        if not preview:
            publish.finish()
            self.assertIsNone(publish.pending())
        return result

    def test_publish_preview_create_and_append(self):
        stack = self.stack(0)
        values = self.metadata("one", "two")
        before = git("show-ref")
        plan = self.apply(stack, "publish", preview=True, metadata=values)
        self.assertEqual(plan["after"][1]["create"], values["two"])
        self.assertEqual(plan["pushes"], ["one", "two"])
        self.assertEqual(self.writes, [])
        self.assertEqual(git("show-ref"), before)
        created = self.apply(stack, "publish", metadata=values)
        self.assertEqual(self.members, [1, 2])
        self.assertEqual(self.pulls[1]["assignees"], [{"login": "me"}])
        self.assertEqual(self.pulls[2]["labels"], [{"name": "feature"}])
        self.assertEqual(self.pulls[2]["body"], "Describe two")
        self.assertTrue(self.pulls[2]["draft"])
        self.assertFalse(self.pulls[1]["draft"])
        self.assertEqual(git("ls-remote", "origin", "refs/heads/three"), "")
        layers = [replace(l, sha=l.local if l.pr else None, author="me") for l in catalogue()[0].layers]
        stack = replace(stack, number=created["number"], layers=layers)
        added = self.apply(stack, "publish", metadata=self.metadata("three"))
        self.assertEqual(added["number"], created["number"])
        self.assertEqual(self.members, [1, 2, 3])
        self.assertEqual(self.writes[-1], "stacks/8/add")

    def test_insert_recovers_lost_pr_and_stack_responses(self):
        stack = self.stack(3)
        git("switch", "-c", "fix", "one")
        fix = self.commit("fix")
        git("switch", "three")
        self.interrupt = "pulls"
        with self.assertRaises(RuntimeError):
            self.apply(stack, "insert", 0, branch="fix", metadata=self.metadata("fix"))
        self.assertEqual(publish.pending(), stack)
        operation = ref(publish.PENDING)
        self.assertEqual(self.remote("two~2"), fix)
        self.assertEqual(ref("three"), stack.layers[2].sha)
        self.interrupt = "stacks"
        with self.assertRaises(RuntimeError):
            self.apply(stack, "resume")
        self.assertEqual(self.members, [1, 4, 2, 3])
        result = self.apply(stack, "resume")
        self.assertEqual(result["operation_id"], operation)
        self.assertEqual(result["number"], 8)
        self.assertEqual(self.writes.count("pulls"), 1)
        self.assertEqual(self.writes.count("stacks"), 1)
        self.assertEqual(self.pulls[2]["base"]["ref"], "fix")
        self.assertEqual(ref("three"), self.remote("three"))
        self.assertEqual(catalogue()[0].tracked, ("one", "fix", "two", "three"))
        self.assertEqual(git("for-each-ref", "refs/pr-stacks/publish"), "")

    def test_reorder_replays_only_owned_commits_and_keeps_local_tip(self):
        stack = self.stack(2)
        linked = self.root / "linked"
        git("worktree", "add", str(linked), "one")
        stack.layers[0] = replace(stack.layers[0], author="other")
        order = ["pr:2", "one", "three"]
        plan = self.apply(stack, "reorder", preview=True, order=order)
        self.assertEqual(plan["approval"], {"one": "other"})
        self.assertEqual(plan["replace"], 7)
        self.assertEqual(plan["temporary_bases"], {2: "main"})
        with self.assertRaises(RuntimeError):
            self.apply(stack, "reorder", order=order)
        self.assertFalse(self.writes)
        self.auto_merge = 2
        self.interrupt = "pulls/2"
        with self.assertRaisesRegex(RuntimeError, "Lost response"):
            self.apply(stack, "reorder", order=order, allow_others=True)
        self.assertEqual(self.members, [])
        self.assertEqual(self.pulls[2]["base"]["ref"], "main")
        self.assertEqual(self.remote("one"), stack.layers[0].sha)
        self.interrupt = None
        self.apply(stack, "resume", allow_others=True)
        self.assertEqual(self.members, [2, 1])
        self.assertEqual(self.pulls[2]["state"], "open")
        self.assertEqual(git("log", "--format=%s", "main..three"), "three\none\nextra\ntwo")
        self.assertEqual(git("status", "--porcelain", cwd=linked), "")
        self.assertTrue((linked / "extra").exists())
        self.assertFalse(git("ls-remote", "origin", "refs/heads/three"))
        self.assertEqual(catalogue()[0].tracked, ("two", "one", "three"))

    def test_split_preserves_discussion_and_partitions_commits(self):
        stack = self.stack(3)
        cut = ref("two^")
        self.apply(stack, "split", 1, branch="part", cut=cut, metadata=self.metadata("part"))
        self.assertEqual(self.members, [1, 4, 2, 3])
        self.assertEqual(self.remote("part"), cut)
        self.assertEqual(self.remote("two"), stack.layers[1].sha)
        self.assertEqual(self.pulls[2]["base"]["ref"], "part")
        self.assertEqual(git("log", "--format=%s", "part..two"), "extra")

    def test_fold_closes_only_after_retarget_and_verification(self):
        stack = self.stack(2)
        self.interrupt = "pulls/2"
        with self.assertRaises(RuntimeError):
            self.apply(stack, "fold", 0, into="pr:2")
        self.assertEqual(self.pulls[1]["state"], "open")
        self.interrupt = None
        result = self.apply(stack, "resume")
        self.assertIsNone(result["number"])
        self.assertEqual(self.pulls[1]["state"], "closed")
        self.assertEqual(self.pulls[2]["base"]["ref"], "main")
        self.assertEqual(catalogue()[0].tracked, ("two", "three"))

    def test_fold_moves_just_the_source_span_to_a_nonadjacent_destination(self):
        stack = self.stack(3)
        self.apply(stack, "fold", 2, into="one")
        self.assertEqual(self.members, [1, 2])
        self.assertEqual(self.pulls[3]["state"], "closed")
        self.assertEqual(git("log", "--format=%s", "main..one"), "three\none")
        self.assertEqual(git("log", "--format=%s", "one..two"), "extra\ntwo")

    def test_fold_into_parent_prevents_github_marking_the_source_merged(self):
        stack = self.stack(2)
        self.auto_merge = 2
        self.apply(stack, "fold", 1, into="one")
        self.assertEqual(self.remote("one"), stack.layers[1].sha)
        self.assertEqual(self.pulls[2]["state"], "closed")
        self.assertIsNone(self.pulls[2]["merged_at"])

    def test_resume_preserves_a_fold_source_that_changed_while_unstacked(self):
        stack = self.stack(3)
        self.interrupt = "stacks/7/unstack"
        with self.assertRaises(RuntimeError):
            self.apply(stack, "fold", 0, into="two")
        git("push", "origin", "three:one")
        with self.assertRaisesRegex(RuntimeError, "Fold source"):
            self.apply(stack, "resume")
        self.assertEqual(self.pulls[1]["state"], "open")
        self.assertEqual(self.writes, ["stacks/7/unstack"])

    def test_lock_and_concurrent_push_stop_recreation(self):
        stack = self.stack(3)
        original = git("show-ref", cwd=self.origin)
        self.locked = [2]
        with self.assertRaisesRegex(RuntimeError, "Locked.*2"):
            self.apply(stack, "reorder", order=["three", "one", "two"])
        self.assertEqual(git("show-ref", cwd=self.origin), original)
        self.members = []
        self.queued = [3]
        with self.assertRaisesRegex(RuntimeError, "queued"):
            self.apply(stack, "resume")
        self.queued = []
        git("push", "origin", "three:one")
        with self.assertRaises(RuntimeError):
            self.apply(stack, "resume")
        self.assertEqual(self.remote("one"), stack.layers[2].sha)
        self.assertEqual(self.remote("two"), stack.layers[1].sha)

    def test_empty_local_insert_and_dirty_worktree(self):
        stack = self.stack(0)
        with self.assertRaises(RuntimeError):
            self.apply(stack, "insert", 0, branch="@{-1}")
        Path("dirty").touch()
        with self.assertRaises(RuntimeError):
            self.apply(stack, "insert", 0, branch="new")
        self.assertIsNone(ref("refs/heads/new"))
        Path("dirty").unlink()
        self.apply(stack, "insert", 0, branch="new")
        self.assertEqual(ref("new"), ref("one"))
        self.assertEqual(catalogue()[0].tracked, ("one", "new", "two", "three"))
        self.assertFalse(self.writes)

    def test_link_preserves_unpushed_commits(self):
        stack = self.stack(3)
        self.members = []
        local = self.commit("unpublished")
        result = self.apply(replace(stack, number=None), "publish")
        self.assertEqual(result["pushes"], [])
        self.assertEqual(self.members, [1, 2, 3])
        self.assertEqual(self.remote("three"), stack.layers[2].sha)
        self.assertEqual(ref("three"), local)
