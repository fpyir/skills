# PR stack CLI

Run `python3 /path/to/manage-pr-stack/stack.py COMMAND` in the target clone. Use a GitHub.com `origin`, Python 3.11+, Git, authenticated `gh` and gh-stack v0.3.0. Use `--json` after the command for structured output. Errors exit nonzero. A failed listing can still include partial results.

## Selectors and reads

Use a GitHub PR URL, `pr:42`, `stack:7`, a branch or a whole Jira key. Omit a single-stack selector to use the current branch. Numbers are scoped to the clone or `--repo owner/name`.

```bash
python3 stack.py list --limit 10 --repo owner/name
python3 stack.py show ABC-12
python3 stack.py show pr:42 --json
python3 stack.py note pr:42 "Wait for the schema change before merging."
python3 stack.py history stack:7
```

`list` sorts stacks with an open PR by the signed-in user by the latest activity across all members. The local section covers the clone's linked worktrees. `show` includes the latest private note. The user-only database at `~/.local/state/pr-stacks/history.sqlite3` follows a published stack across clones and replacement numbers on this machine. Local histories belong to the Git common directory and bottom branch.

## Updates and merges

```bash
python3 stack.py update stack:7 --preview
python3 stack.py update stack:7 --after pr:42 --preview
python3 stack.py push pr:42 --preview
python3 stack.py merge pr:42 --method squash --preview
```

Remove `--preview` to execute the displayed scope. Fetch missing objects with `git fetch origin` before previewing. Only use `--allow-others` after permission for the displayed branches and links.

A full update starts at trunk. `--after` fixes the selected published head. `push` first publishes that PR's committed work. Both continue through all descendants. Updates include local commits on open PRs and link an unambiguous, wholly owned PR chain. A branch rebased locally from its published head, once or more with `git rebase`, `git rebase --update-refs` or `gh stack rebase`, replaces that head. If it already contains its new parent, it is pushed as it is. `rebases` lists the branches the update rebases. Every other branch in `pushes` goes up unchanged. A dirty unpublished layer defers that layer and everything above it. Clean unpublished layers stay local.

A PR selects a merge through that layer. A stack number selects all open members. Methods are `squash`, `merge` and `rebase`.

## Publication and restructuring

Pass a JSON file keyed by new PR branch. Set `assignee` to a login, `@me` or an empty string. Use an empty list for no labels.

```json
{
  "fixes": {
    "title": "[ABC-12] Preserve the selected row",
    "body": "Keep selection after sorting. Tested with the table suite.",
    "labels": ["bugfix"],
    "assignee": "@me",
    "draft": false
  }
}
```

These commands illustrate separate operations. Include metadata for every new PR through the last published branch. Leave any unpublished suffix out of the file.

```bash
python3 stack.py publish fixes --metadata prs.json --preview
python3 stack.py insert fixes --after pr:42 --metadata prs.json --preview
python3 stack.py reorder stack:7 pr:41 pr:43 pr:42 local-tip --preview
python3 stack.py split pr:42 --before extraction --cut HEAD~2 --metadata extraction.json --preview
python3 stack.py fold pr:42 --into pr:43 --preview
```

For an insert below a published child, prepare a branch with commits based on the chosen parent. A local tip can start empty. Reorder every active layer exactly once. For a split, `--cut` is the last commit of the extracted prefix. For a hunk selection, prepare that prefix as commits first. The remaining commits keep the source PR.

A reorder can temporarily retarget a PR to trunk. Otherwise GitHub can mark it merged when the old base gains its head. The final order determines the new bases. A fold closes the source after verifying the destination.

## Recover an operation

- After a lease rejection, fetch and preview again. A rejected atomic push changes no member of the batch.
- For a rebase conflict use the reported checkout. Resolve and stage the files, then use `gh stack rebase --continue` or `git rebase --continue` with the command that started the rebase. Use its `--abort` to cancel. Run `python3 stack.py restore` after completion or abort, then preview the remaining work.
- A failed stash restore keeps its recovery ref and SHA. Inspect the index, files and stash before resolving. Never reapply over existing edits. Remove only the reported pin after verification. Successful restores keep the ordinary Git stash entry.
- For interrupted publication run `python3 stack.py resume --preview` in the same clone. Check the order and approvals, then run `python3 stack.py resume`. It compares live refs, PRs and membership against the plan pinned in Git. Stop on locked members or unexpected changes. Keep the recovery refs until verification succeeds.
