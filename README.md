# Skills

My personal instructions, skills and subagents for coding agents.

## Personal instructions

[My Codex AGENTS.md](codex/AGENTS.md) covers how I plan, write, verify and review code. Copy the sections you want into `~/.codex/AGENTS.md`. Adjust the AWS and GitHub CLI rules for your setup. The review and pstack sections assume you have `simplicity-reviewer` and pstack installed.

## Available skills

| Skill | Description |
| --- | --- |
| [Field Guide Explainer](field-guide-explainer/) | Create self-contained HTML explainers with forest-green panels, editorial typography, annotated examples, and interactive diagrams. Includes a starter page, a design-system reference, and a complete IFC example. |
| [Manage PR Stack](manage-pr-stack/) | Inspect, update, publish, restructure and merge GitHub PR stacks. |
| [List PR Stacks](list-pr-stacks/) | Find active GitHub stacks and unpublished layers in linked worktrees. |
| [Review PR Feedback](review-pr-feedback/) | Triage feedback, implement fixes and propagate requested pushes through a stack. |
| [Service Design](service-design/) | Design, implement, call and review TypeScript services using a shared standard for contracts, data ownership and tests. |

## Usage

Copy the complete directory for the skill you want into your coding agent's skills directory. Keep its supporting assets, references, and scripts alongside `SKILL.md`.

You can also install a single skill with the [Skills CLI](https://github.com/vercel-labs/skills). Run the first command in a project to share Service Design with the team, or the second for your own use across projects.

```sh
npx skills add fpyir/skills --skill service-design
npx skills add fpyir/skills --skill service-design --global
```

In Codex, try `Use $service-design to review the checkout service and its callers in this diff.` In Claude Code, start with `/service-design`.

Service Design reads `docs/standards/service_design.md` in the target repository when present, even with a global install. If your standard lives elsewhere, point to it from your repository's agent instructions. Project rules take precedence over the skill's defaults. For example, a team could require broader reviews.

> For every service change, review the entire affected service and its tests. Report existing violations separately from regressions.

Install the three PR skills side by side. They share [one CLI](manage-pr-stack/docs/cli-reference.md). Use Python 3.11 or later, Git, an authenticated GitHub CLI and [gh-stack v0.3.0](https://github.com/github/gh-stack/releases/tag/v0.3.0). Run `gh extension install github/gh-stack --pin v0.3.0` for a new installation.

Run `python3 -m unittest discover -s manage-pr-stack/tests` before changing the extension version. Check that `list` shows unpublished branches from another worktree. Enumeration reads the extension's internal catalogue.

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
