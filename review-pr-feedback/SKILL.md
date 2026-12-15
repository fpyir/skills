---
name: review-pr-feedback
description: Synthesize and address feedback on an existing pull request. Use when the user asks to triage or implement findings from GitHub reviews, bots, CI, agent reviews or their own notes.
---

# Review PR Feedback

## Overview

Use this skill for the second-pass implementation phase of a PR. Gather all relevant feedback, reduce it into an actionable fix plan, implement the approved fixes, validate them, and prepare the PR for another review pass.

## Core Rules

- Preserve user work. Inspect the worktree before editing and do not revert unrelated changes.
- Do not maintain backwards compatibility unless the user explicitly requests it.
- If a change touches persisted data, migrations, serialized formats, API contracts with stored clients, or saved drawing/state upgrades, stop and ask the user how to handle compatibility.
- Ask before resolving review threads, dismissing comments, marking CI as ignored or force-pushing outside the requested stack operation.
- Prefer connector tools for GitHub/Jira/Slack when available. Use `gh` for GitHub details when connector coverage is insufficient, especially for unresolved review threads.

## Workflow

1. Identify the PR.
   - Use the current branch unless the user provides a PR URL or number.
   - Confirm the repository root, current branch, dirty state, and PR base.
   - If there is no PR yet, say so and offer to use `raise-my-pr` after the implementation is ready.

2. Gather feedback.
   - Read unresolved GitHub review threads and inline comments.
   - Read review bot comments, CI failures, and summary comments that contain actionable findings.
   - Include user-provided notes verbatim in the input set.
   - If multiple sources disagree, preserve the disagreement instead of flattening it away.

3. Triage findings.
   - Group duplicates by underlying issue.
   - Classify each group as `fix`, `already addressed`, `needs decision`, or `not actionable`.
   - For `not actionable`, keep the reasoning brief and evidence-based.
   - For `needs decision`, ask the user before editing.

4. Propose a fix plan before broad edits.
   - For small obvious fixes, the plan can be a short paragraph.
   - For broad or risky changes, list the feedback groups, intended files, validation commands, and any open questions.
   - If the user already gave precise edits, execute those edits directly and keep scope tight.

5. Implement.
   - Make the smallest coherent change that resolves the accepted feedback.
   - Follow existing repo patterns before introducing new abstractions.
   - Avoid opportunistic refactors unless they directly remove complexity required by the feedback.
   - Keep each commit-sized batch focused on related findings.

6. Validate.
   - Run focused tests, lint, format, and typecheck commands appropriate to the files touched.
   - Prefer package-level commands from the affected package when the repository provides them.
   - If `vue-tsc` crashes with `Cannot read properties of undefined (reading 'flags')`, follow the repository's AGENTS.md triage steps before treating it as a code issue.

7. Commit and push only when requested.
   - If the user asks to commit, use the `commit` skill.
   - Before a requested push, use [manage-pr-stack](../manage-pr-stack/SKILL.md) to check the PR's stack and local descendants. Stop on discovery errors.
   - For a stacked PR, preview and run `python3 <skills-dir>/manage-pr-stack/stack.py push pr:N`. The requested push includes descendant propagation. Ask once about affected teammates' branches. Do not run a second update.
   - For a standalone PR, confirm the head and push the current branch normally.

## Final Response

Lead with the feedback groups addressed, then mention validation results, commits/pushes if performed, and any remaining review items or decisions for the user.
