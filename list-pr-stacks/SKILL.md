---
name: list-pr-stacks
description: List my active GitHub PR stacks across repositories and unpublished layers across local worktrees. Use for recent activity or finding a stack. Read-only.
---

# List PR stacks

Run the [shared CLI](../manage-pr-stack/stack.py) from the user's checkout. Use the absolute script path next to this skill. Outside a clone, the list covers GitHub only.

```bash
python3 <skills-dir>/manage-pr-stack/stack.py list
python3 <skills-dir>/manage-pr-stack/stack.py list --repo owner/repo --limit 10 --json
```

Show each repository, stack number, trunk, ordered PR links, open count and latest update. Keep teammates and merged parents. An update can come from a reviewer or bot. The limit applies to published stacks.

Keep unpublished branches in a separate local section with their worktree paths. Include the local section even if GitHub fails. Report errors separately and label incomplete results.

Use [manage-pr-stack](../manage-pr-stack/SKILL.md) to inspect one stack or make changes.
