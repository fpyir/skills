# Skills

Some skills and subagents I've made for coding agents.

## Available skills

| Skill | Description |
| --- | --- |
| [Field Guide Explainer](field-guide-explainer/) | Create self-contained HTML explainers with forest-green panels, editorial typography, annotated examples, and interactive diagrams. Includes a starter page, a design-system reference, and a complete IFC example. |
| [Manage PR Stack](manage-pr-stack/) | Coordinate stacked pull requests across GitHub, Jira, and local Git using durable stack records, a Python CLI, and a rebase helper. |
| [List PR Stacks](list-pr-stacks/) | List Manage PR Stack's stack records, most recently active first, as a Markdown table. Install it next to `manage-pr-stack`. |

## Usage

Copy the complete directory for the skill you want into your coding agent's skills directory. Keep its supporting assets, references, and scripts alongside `SKILL.md`.

For example, invoke Field Guide Explainer with:

```text
Use $field-guide-explainer to explain how database indexes work
as a self-contained visual HTML guide.
```

Each skill's `SKILL.md` describes when to use it and how it works.

## Available subagents

| Subagent | Description |
| --- | --- |
| [Simplicity Reviewer](claude/agents/simplicity-reviewer.md) | Review a finished change for the same behaviour with less code and fewer concepts. It tries each proposed cut in a scratch Git worktree and reports the measured line saving against your line estimate. Needs `git`, `rsync`, and `npx` (for `cloc`). |

Copy the subagent's file into `~/.claude/agents/` for Claude Code. Claude delegates to it when a task matches its description, or you can ask for it by name:

```text
Run the simplicity-reviewer subagent against origin/main.
Estimate: 120 lines. The change adds CSV export to the reports page.
```

## License

[MIT](LICENSE)
