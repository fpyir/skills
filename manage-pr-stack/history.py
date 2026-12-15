import json
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from common import Stack, common_dir


def database() -> Path:
    return Path.home() / ".local/state/pr-stacks/history.sqlite3"


def identity(stack: Stack) -> str:
    if stack.number:
        return json.dumps([stack.host, stack.repo_id, "stack", stack.number])
    bottom = stack.layers[0]
    if bottom.pr:
        return json.dumps([stack.host, stack.repo_id, "pr", bottom.pr])
    return json.dumps([str(common_dir()), bottom.branch])


def read(stack: Stack) -> list[dict]:
    path = database()
    if not path.exists():
        return []
    with closing(sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)) as db:
        rows = db.execute("""
            SELECT data FROM events JOIN identities USING(history)
            WHERE identity = ? ORDER BY events.rowid
        """, (identity(stack),))
        return [json.loads(row[0]) for row in rows]


def snapshot(stack: Stack) -> dict:
    return {
        "stack": stack.number,
        "layers": [{
            "branch": layer.branch, "pr": layer.pr, "base": layer.base,
            "head": layer.sha, "local": layer.local, "state": layer.state, "queued": layer.queued,
        } for layer in stack.layers],
    }


def record(before: Stack, after: Stack, intent: str, *, note=None, branches=(),
           result="completed", remaining="", operation=None):
    path = database()
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    path.touch(mode=0o600, exist_ok=True)
    old = identity(before)
    new = old if result == "partial" else identity(after)
    event = {"at": datetime.now(timezone.utc).isoformat(), "intent": intent, "result": result}
    if note:
        event["note"] = note
    else:
        event.update(before=snapshot(before), after=snapshot(after),
                     branches=list(branches), remaining=remaining)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TABLE IF NOT EXISTS identities(identity TEXT PRIMARY KEY, history TEXT)")
        db.execute("CREATE TABLE IF NOT EXISTS events(operation TEXT PRIMARY KEY, history TEXT, data TEXT)")
        rows = db.execute("SELECT DISTINCT history FROM identities WHERE identity IN (?, ?)", (old, new))
        ids = [row[0] for row in rows]
        key = ids[0] if ids else uuid4().hex
        for other in ids[1:]:
            db.execute("UPDATE events SET history=? WHERE history=?", (key, other))
            db.execute("UPDATE identities SET history=? WHERE history=?", (key, other))
        if not before.number and not before.layers[0].pr and old != new:
            db.execute("DELETE FROM identities WHERE identity=?", (old,))
        else:
            db.execute("INSERT OR IGNORE INTO identities VALUES (?, ?)", (old, key))
        db.execute("INSERT OR IGNORE INTO identities VALUES (?, ?)", (new, key))
        db.execute("""
            INSERT INTO events VALUES (?, ?, ?)
            ON CONFLICT(operation) DO UPDATE SET data=excluded.data
        """, (operation or uuid4().hex, key, json.dumps(event)))
