---
name: manage-pr-stack
description: Inspect, navigate, update, publish, restructure or merge one GitHub PR stack or a local gh-stack chain. Use for stacked pushes, review fixes, descendant rebases, Jira selectors and private handoffs.
---

# Manage a PR stack

Run [stack.py](stack.py) by absolute path from the target clone. See the [command reference](docs/cli-reference.md) for arguments, publication metadata and recovery. For an overview across repositories use [list-pr-stacks](../list-pr-stacks/SKILL.md).

## Find the work

1. Run `python3 <skill-dir>/stack.py show <selector> --json`. Omit the selector for the current branch. Use the PR URL or `--repo owner/name` outside the target checkout.
2. Use Jira only for discovery. If a story does not identify the work, expand it to child keys with the Jira connector and look those up. Keep stacks separate even when they share a ticket. Ask which stack if several match. Ask which layer only for a layer-specific operation.
3. Inspect GitHub order, live bases, heads and local tracking. If the orders disagree, show both and ask which to keep. Review the selected PR against its live base. A merged parent can still have a position.
4. For edits, run `gh stack checkout <PR-URL> --print-path` and work in the returned checkout. Navigate with `gh stack up`, `down`, `bottom` or `top`. Keep read-only requests in the original checkout.

## Choose the operation

| Request | Command after `python3 <skill-dir>/stack.py` |
| --- | --- |
| Update the stack from its latest trunk | `update stack:7` |
| I pushed PR 42, update its descendants | `update stack:7 --after pr:42` |
| Push a fix to PR 42 | `push pr:42` |
| Merge through PR 42 | `merge pr:42` |
| Merge every open PR | `merge stack:7` |

Use `push` for every requested agent push to a stacked PR, including [review fixes](../review-pr-feedback/SKILL.md). It pushes the selected head and propagates once through the tip. Never feed the resulting batch back into `push`. Wait for a request after a manual push.

Run the command with `--preview` first. Show the affected branches, which of them are rebased and which are pushed as they are, local commits to publish, deferred paths and any proposed links. A clear request authorizes the operation, including necessary rewrites of the user's own branches. Ask once for all affected teammates' branches and mixed-author links. Pass `--allow-others` only after permission. Recheck the scope if heads change.

For a merge, show every PR through the target. Use squash by default. Honor a requested method, repository restrictions and the merge queue. Report queued work separately. Read back the survivors' live bases before updating them.

## Publish or restructure

Start a local stack with `gh stack init --base <trunk> <bottom>`. Add layers with `gh stack add <branch>`. Keep local tracking changes in the extension.

Follow the repository's PR template and conventions for titles, descriptions, labels and assignees when available. Mark finished layers ready and unfinished ones draft unless directed otherwise. Preview the complete proposal together, including old and new order, bases, temporary retargets, creates, pushes, closures and replacement stacks. A clear request authorizes the necessary PRs and stack recreation. Publish immediately after showing the proposal.

For a split, prepare the selected commits or hunks and keep the original PR with its main purpose. Ask if that purpose is unclear. For a fold, name the destination whose discussion survives. If asked to drop a layer, clarify where its work belongs.

## Finish or recover

Resolve straightforward conflicts in the owning checkout. Pause for judgment on committed changes and hold descendant pushes. The parent fix can stand. Follow the [recovery commands](docs/cli-reference.md#recover-an-operation) printed for the failed step.

Report what changed, any replacement number, checks, reviews, local edits and outstanding work. Monitor CI only on request.

In the final reply, name every branch in `deferred` and give the worktree path where uncommitted edits blocked the update. Run `git merge-base --is-ancestor <parent-sha> <first-deferred-branch>` using the parent's current head (published SHA for a PR). If the branch is behind, say to commit or stash the edits, then rebase the branch onto its named parent and replay the layers above it.

Save a private note when asked or when a consequential decision would otherwise be lost. Keep notes out of PR bodies and comments.
