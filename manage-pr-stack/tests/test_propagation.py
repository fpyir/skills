import sys
import unittest
from contextlib import chdir
from dataclasses import replace
from pathlib import Path
from shutil import which
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from common import Layer, Stack, git, ref, run
from propagation import atomic_push, restore, update


class Propagation(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(chdir(root))
        git("init", "--bare", "-b", "main", "remote")
        git("init", "-b", "main", "client")
        self.enterContext(chdir(root / "client"))
        git("config", "user.name", "Tester")
        git("config", "user.email", "test@example.invalid")
        git("config", "commit.gpgsign", "false")
        git("remote", "add", "origin", str(root / "remote"))
        self.commit("main")
        layers = []
        base = "main"
        for i, branch in enumerate(["one", "two", "three", "four"], 1):
            git("switch", "-c", branch)
            self.commit(branch)
            layers.append(Layer(branch, base, i, ref(branch), "me", "OPEN", boundary=ref(base)))
            base = branch
        self.stack = Stack("test/project", "id", 1, "main", layers, viewer="me")
        self.before = {layer.branch: layer.sha for layer in layers}
        git("push", "origin", "main", *self.before)
        self.two = root / "linked two"
        git("worktree", "add", str(self.two), "two")

    def commit(self, message, file=None, path=Path(".")):
        (path / (file or message)).write_text(message + "\n")
        git("add", file or message, cwd=path)
        git("commit", "-m", message, cwd=path)
        return git("rev-parse", "HEAD", cwd=path)

    def remote(self, name):
        return git("rev-parse", f"refs/heads/{name}", cwd="../remote")

    def update(self, after=1, *, push=False, preview=False):
        return update(self.stack, after, push=push, preview=preview, allow_others=False)

    def test_push_through_tip_restores_edits_in_both_worktrees(self):
        fixed = self.commit("fix", path=self.two)
        local = self.commit("additional")
        for path in [self.two, Path(".")]:
            (path / "one").write_text("staged")
            git("add", "one", cwd=path)
            (path / "one").write_text("unstaged")
            (path / "loose").write_text("untracked")
        preview = self.update(push=True, preview=True)
        self.assertIn(local[:7], str(preview["commits"]))
        self.assertEqual(preview["rebases"], ["three", "four"])
        self.assertEqual(self.remote("two"), self.before["two"])
        result = self.update(push=True)
        self.assertEqual(result["pushes"], ["two", "three", "four"])
        self.assertEqual(self.remote("two"), fixed)
        self.assertEqual(self.remote("three^"), fixed)
        self.assertEqual(self.remote("four^^"), self.remote("three"))
        self.assertEqual(git("show", "four:additional"), "additional")
        for path in [self.two, Path(".")]:
            self.assertEqual(git("show", ":one", cwd=path), "staged")
            self.assertEqual((path / "one").read_text(), "unstaged")
            self.assertEqual((path / "loose").read_text(), "untracked")
        self.assertEqual(git("for-each-ref", "refs/pr-stacks/stashes"), "")

    def test_atomic_lease_rejects_all_after_concurrent_push(self):
        heads = {"three": self.commit("first"), "four": self.commit("second")}
        git("push", "origin", "four:three")
        with self.assertRaises(RuntimeError):
            atomic_push(heads, self.before)
        self.assertEqual(self.remote("three"), heads["four"])
        self.assertEqual(self.remote("four"), self.before["four"])

    def test_retry_after_remote_rejection_keeps_both_sides(self):
        fixed = self.commit("fix", path=self.two)
        git("push", "origin", "two")
        self.stack.layers[1] = replace(self.stack.layers[1], sha=fixed)
        self.commit("extra")
        hook = Path("../remote/hooks/pre-receive")
        hook.symlink_to(which("false"))
        with self.assertRaises(RuntimeError):
            self.update()
        self.assertEqual(self.remote("three"), self.before["three"])
        hook.unlink()
        self.assertEqual(self.update()["pushes"], ["three", "four"])
        self.assertEqual(self.remote("four~3"), fixed)
        self.assertEqual(git("show", "four:extra"), "extra")

    def test_fixed_parent_does_not_leak_private_parent_commits_through_a_child(self):
        private = self.commit("private", path=self.two)
        git("rebase", "--onto", "two", self.before["two"], "three")
        self.commit("child")
        self.update()
        self.assertEqual(ref("two"), private)
        self.assertEqual(self.remote("three~2"), self.before["two"])
        self.assertNotIn("private", git("ls-tree", "--name-only", self.remote("four")))

    def test_manual_rewrite_holds_remote_parent_and_defers_dirty_local_tip(self):
        (self.two / "two").write_text("replacement")
        git("commit", "-am", "amend", "--amend", cwd=self.two)
        git("push", "--force-with-lease", "origin", "two")
        remote = ref("two")
        self.stack.layers[1] = replace(self.stack.layers[1], sha=remote)
        self.stack.layers[2] = replace(self.stack.layers[2], boundary=None)
        self.stack.layers[3] = Layer("four", "three")
        local = self.commit("local", path=self.two)
        Path("loose").write_text("defer")
        result = self.update()
        self.assertEqual(result["deferred"], ["four"])
        self.assertEqual(result["paths"]["four"], str(Path.cwd()))
        self.assertEqual(self.remote("three^"), remote)
        self.assertEqual(ref("two"), local)
        self.assertEqual(ref("four"), self.before["four"])
        self.assertEqual(Path("loose").read_text(), "defer")

    def test_manual_rewrite_without_a_known_boundary_stops_before_replay(self):
        (self.two / "two").write_text("replacement")
        git("commit", "-am", "amend", "--amend", cwd=self.two)
        git("push", "--force-with-lease", "origin", "two")
        self.stack.layers[1] = replace(self.stack.layers[1], sha=ref("two"))
        self.stack.layers[2] = replace(self.stack.layers[2], boundary=None)
        git("reflog", "expire", "--expire=now", "refs/heads/two", "refs/remotes/origin/two")
        with self.assertRaisesRegex(RuntimeError, "previous parent"):
            self.update()
        self.assertEqual(ref("three"), self.before["three"])
        self.assertEqual(self.remote("four"), self.before["four"])

    def test_commit_conflict_holds_all_descendants_and_restores_after_abort(self):
        parent = self.commit("fix", "one", self.two)
        self.commit("conflict", "one")
        Path("loose").write_text("saved")
        with self.assertRaisesRegex(RuntimeError, "rebase --abort"):
            self.update(push=True)
        self.assertEqual(self.remote("two"), parent)
        for name in ("three", "four"):
            self.assertEqual(self.remote(name), self.before[name])
        git("rebase", "--abort")
        restore()
        self.assertEqual(Path("loose").read_text(), "saved")

    def test_retry_after_manual_resolution_keeps_only_the_resolved_commit(self):
        parent = self.commit("parent", "one", self.two)
        self.commit("conflict", "one")
        with self.assertRaisesRegex(RuntimeError, "rebase --continue"):
            self.update(push=True)
        Path("one").write_text("resolved")
        git("add", "one")
        git("-c", "core.editor=true", "rebase", "--continue")
        resolved = ref("four")
        self.stack.layers[1] = replace(self.stack.layers[1], sha=parent)
        self.update()
        self.assertEqual(self.remote("four"), resolved)
        self.assertEqual(self.remote("four~3"), parent)

    def test_stack_rebased_twice_locally_is_pushed_as_it_is(self):
        git("worktree", "remove", str(self.two))
        for file in ("two", "later"):
            git("switch", "main")
            self.commit("trunk", file)
            git("push", "origin", "main")
            git("rebase", "-Xtheirs", "--update-refs", "main", "four")
        heads = {name: ref(name) for name in self.before}
        preview = self.update(None, preview=True)
        self.assertEqual(preview["pushes"], list(heads))
        self.assertEqual(preview["rebases"], [])
        self.update(None)
        self.assertEqual({name: self.remote(name) for name in heads}, heads)
        self.assertEqual({name: ref(name) for name in heads}, heads)

    def test_squash_merge_replays_the_first_survivor_onto_its_live_base(self):
        git("switch", "main")
        git("merge", "--squash", "two")
        git("commit", "-m", "squash")
        git("push", "origin", "main")
        for index in (0, 1):
            self.stack.layers[index] = replace(self.stack.layers[index], state="MERGED")
        self.stack.layers[2] = replace(self.stack.layers[2], base="main")
        result = self.update(None)
        self.assertEqual(result["pushes"], ["three", "four"])
        self.assertEqual(self.remote("four~2"), self.remote("main"))

    def test_github_already_rebased_survivors_after_partial_merge(self):
        git("switch", "main")
        git("merge", "--squash", "two")
        git("commit", "-m", "squash")
        git("push", "origin", "main")
        git("switch", "--detach")
        git("cherry-pick", "three", "four")
        git("push", "--force-with-lease", "origin", "HEAD^:three", "HEAD:four")
        for index in (0, 1):
            self.stack.layers[index] = replace(self.stack.layers[index], state="MERGED")
        self.stack.layers[2] = replace(self.stack.layers[2], base="main", sha=ref("HEAD^"))
        self.stack.layers[3] = replace(self.stack.layers[3], sha=ref("HEAD"))
        self.assertEqual(self.update()["pushes"], [])
        self.assertEqual(ref("three"), self.remote("three"))
        self.assertEqual(ref("four"), self.remote("four"))

    def test_restore_conflict_keeps_sha_after_publishing(self):
        self.commit("committed", "one", self.two)
        Path("one").write_text("mine")
        with self.assertRaisesRegex(RuntimeError, "refs/pr-stacks/stashes"):
            self.update(push=True)
        self.assertEqual(self.remote("four"), ref("four"))
        self.assertEqual(git("show", "four:one"), "committed")
        sha = git("for-each-ref", "--format=%(objectname)", "refs/pr-stacks/stashes")
        self.assertEqual(git("show", f"{sha}:one"), "mine")

    def test_native_update_of_tracked_stack_uses_latest_trunk(self):
        run("gh", "stack", "init", "--base", "main", *self.before)
        self.stack = replace(self.stack, tracked=tuple(self.before))
        git("switch", "main")
        trunk = self.commit("upstream")
        git("push", "origin", "main")
        self.update(None)
        self.assertEqual(self.remote("four~4"), trunk)
        self.assertEqual(git("branch", "--show-current"), "main")

    def test_preview_does_not_fetch_objects_or_change_refs(self):
        git("clone", "../remote", "../other")
        git("config", "user.name", "Tester", cwd="../other")
        git("config", "user.email", "test@example.invalid", cwd="../other")
        git("config", "commit.gpgsign", "false", cwd="../other")
        upstream = self.commit("new", path=Path("../other"))
        git("push", "origin", "main", cwd="../other")
        before = git("show-ref")
        with self.assertRaisesRegex(RuntimeError, "fetch"):
            self.update(None, preview=True)
        self.assertEqual(git("show-ref"), before)
        self.assertIsNone(ref(upstream + "^{commit}"))

    def test_reconcile_divergent_commits_and_keep_clean_local_tip_private(self):
        self.commit("upstream", path=self.two)
        git("push", "origin", "two")
        self.stack.layers[1] = replace(self.stack.layers[1], sha=ref("two"))
        git("switch", "--detach", self.before["two"], cwd=self.two)
        git("switch", "-C", "two", cwd=self.two)
        self.commit("local", path=self.two)
        self.stack.layers[3] = Layer("four", "three")
        self.update(push=True)
        self.assertEqual(git("show", "two:local"), "local")
        self.assertEqual(git("show", "two:upstream"), "upstream")
        self.assertEqual(ref("four^"), self.remote("three"))
        self.assertEqual(self.remote("four"), self.before["four"])

    def test_requires_approval_and_rejects_queue_before_any_push(self):
        self.commit("fix", path=self.two)
        self.stack.layers[3] = replace(self.stack.layers[3], author="other")
        self.assertEqual(self.update(push=True, preview=True)["approval"], {"four": "other"})
        with self.assertRaisesRegex(RuntimeError, "other"):
            self.update(push=True)
        self.stack.layers[3] = replace(self.stack.layers[3], queued=True)
        with self.assertRaisesRegex(RuntimeError, "queue"):
            self.update(push=True)
        self.assertEqual(self.remote("two"), self.before["two"])
