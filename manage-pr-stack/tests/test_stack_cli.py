import json
import os
import sys
import tempfile
import unittest
from contextlib import chdir, redirect_stdout
from dataclasses import replace
from io import StringIO
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import stack
from common import Layer, Stack, git


class StackCLI(unittest.TestCase):
    def setUp(self):
        home = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(chdir(home))
        self.enterContext(patch.dict(os.environ, HOME=home))
        git("init", "-q", "-b", "main")
        git("remote", "add", "origin", "https://github.com/test/project.git")
        self.layers = [
            Layer("a", "main", 1, "a1", "me", "OPEN"),
            Layer("b", "a", 2, "b1", "me", "OPEN"),
            Layer("c", "b", 3, "c1", "me", "OPEN"),
            Layer("d", "c"),
        ]
        self.stack = Stack("test/project", "R1", 7, "main", self.layers, "me")

    def cli(self, *args):
        with patch.object(sys, "argv", ["stack.py", *args, "--json"]), redirect_stdout(StringIO()) as out:
            self.assertEqual(stack.main(), 0)
        return json.loads(out.getvalue())

    def test_partial_merge_reads_back_survivors_and_preserves_handoff(self):
        after = replace(self.stack, layers=[
            replace(self.layers[0], state="MERGED"), replace(self.layers[1], state="MERGED"),
            replace(self.layers[2], base="main"), self.layers[3],
        ])
        with patch.object(stack, "resolve", return_value=(self.stack, 1)) as resolve, patch.object(stack, "run") as gh:
            self.assertEqual(self.cli("merge", "pr:2", "--preview")["merge"], [1, 2])
            gh.assert_not_called()
            self.assertEqual(self.cli("history", "pr:2"), [])
            self.cli("note", "pr:2", "Keep C open")
            gh.return_value = "merged"
            resolve.side_effect = [(self.stack, 1), (after, None), (after, 2), (after, 2)]
            result = self.cli("merge", "pr:2")
            gh.assert_called_once_with("gh", "stack", "merge", "2", "--yes", "--squash")
            self.assertEqual(result["merged"], [1, 2])
            self.assertEqual(result["stack"]["layers"][2]["base"], "main")
            self.assertEqual(self.cli("show", "pr:3")["note"], "Keep C open")
            self.assertEqual(self.cli("history", "pr:3")[-1]["branches"], ["a", "b"])

    def test_whole_stack_queue(self):
        queued = replace(self.stack, layers=[replace(l, queued=bool(l.pr)) for l in self.layers])
        with patch.object(stack, "resolve", side_effect=[(self.stack, None), (queued, None)]), \
                patch.object(stack, "run", return_value="queued") as gh:
            result = self.cli("merge", "stack:7", "--method", "rebase")
            gh.assert_called_once_with("gh", "stack", "merge", "7", "--yes", "--rebase")
            self.assertEqual(result["queued"], [1, 2, 3])
            self.assertEqual(result["merged"], [])
