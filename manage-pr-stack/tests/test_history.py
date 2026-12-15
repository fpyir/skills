import os
import subprocess
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import history
from common import Layer, Stack


class HistoryTest(unittest.TestCase):
    def test_handoff(self):
        with tempfile.TemporaryDirectory() as home, patch.dict(os.environ, HOME=home):
            here = Path.cwd()
            self.addCleanup(os.chdir, here)
            for name in ("one", "two"):
                subprocess.run(["git", "init", "-q", Path(home) / name], check=True)
            os.chdir(Path(home) / "one")
            local = Stack("owner/project", "R1", None, "main", [Layer("a", "main"), Layer("b", "a")])
            self.assertEqual(history.read(local), [])
            self.assertFalse(history.database().exists())
            history.record(local, local, "note", note="Hold for migrations")
            moved = replace(local, layers=[Layer("b", "main"), Layer("a", "b")])
            history.record(local, moved, "reorder")
            self.assertEqual(history.read(local), [])
            first = replace(moved, number=12)
            history.record(moved, first, "publish", result="partial", operation="publish-1")
            self.assertEqual(history.read(moved)[-1]["result"], "partial")
            history.record(moved, first, "publish", operation="publish-1")
            self.assertEqual([entry["intent"] for entry in history.read(first)], ["note", "reorder", "publish"])
            second = replace(first, number=31)
            history.record(first, second, "insert")
            self.assertEqual(history.database().stat().st_mode & 0o777, 0o600)
            self.assertEqual(history.read(moved), [])
            os.chdir(Path(home) / "two")
            self.assertEqual(history.read(second)[0]["note"], "Hold for migrations")
            self.assertEqual(history.read(first), history.read(second))
            self.assertEqual(history.read(replace(second, repo_id="R2")), [])
            self.assertEqual(history.read(replace(second, host="other")), [])
