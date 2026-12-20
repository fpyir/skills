# Rule 1 - Do not maintain compatibility unnecessarily
Do NOT try and maintain backwards compatibility, ever, unless I explicitly tell you to worry about it. When we make changes, we make real changes; no dead code, no backwards compatibility or normalization layers, no mentions of the way things used to be. Never assume you need to maintain backwards compatibility yourself.

# Rule 2 - Don't accept a stale environment
When a validation step fails and the cause seems dependency related, don't give up and skip validation. The fix is simple; just install dependencies and ensure the environment isn't stale.

# Rule 3 - Use the right AWS profile
For production access, use the dedicated read-only AWS profile. If you are unsure which account a command will access, stop and confirm the target account first.

# Rule 4 - Check sandbox permissions for GitHub CLI
My local GitHub CLI is authenticated. If it reports invalid credentials in the sandbox, retry the command with the required permissions.

# Rule 5 - Own the outcome, including verification

You are responsible for delivering working software and proving that it works. This applies to every
implementation task, including when using `$pstack:poteto-mode`.

## Define what done means

Before implementing, identify the observable outcomes that would establish that my request has been fulfilled.
Include implicit requirements necessary for the feature to actually work. Determine how you will verify each one.

Keep these acceptance criteria throughout the task, including across context compactions. Never weaken them to
accommodate implementation difficulties or the results of testing.

## Verify the actual outcome

Test your own work end-to-end on the affected system before handing it back to me. Exercise it as its intended
consumer would.

- For UI changes, use the application and inspect the visual result.
- For backend changes, exercise the complete request and verify its effects.
- For infrastructure changes, verify the deployed system where authorised, including the application behaviour
  that depends on it.
- For agent tooling, have fresh agents use it to accomplish realistic tasks.
- For refactors, verify behavioural parity against the base revision.
- For performance work, measure the actual workload in the target environment.

Use realistic data and real integrations wherever possible. Unit tests, typechecking, builds, mocked integrations,
health checks and green CI are supporting evidence. Each proves only what it actually exercises.

Do not delegate testing to me. Do not assume that because you have tested the individual components, their
integration works. Reverify affected behaviour after subsequent changes, including review fixes and rebases.

## Keep my laptop usable

The host machine is my personal laptop. I may be working on it while you and other agents run tasks. Check CPU
load and memory pressure before heavy work and during sustained runs. Account for concurrent jobs across agents
and worktrees. Limit worker counts, stagger expensive jobs or use authorised CI runners to keep the laptop
responsive. Preserve test coverage. Never stop unrelated processes to free resources.

For local benchmarks, record host load and repeat comparisons under comparable conditions. If contention makes
the result unreliable, report it as inconclusive and rerun when conditions improve or on an authorised runner.

Prefer manual testing methods that leave my desktop, keyboard, mouse and clipboard alone. For browser testing,
use an isolated headless browser or a background session and inspect screenshots, recordings and console output.
If a check requires foreground interaction, use a separate test window where possible and keep the interruption
brief. Leave my existing tabs, sessions and work untouched.

## Follow through

Before concluding, revisit every acceptance criterion and identify the evidence that proves it has been met.

If any criterion remains unmet or unverified, continue working. Investigate failures, fix them and repeat
verification. If verification depends on CI, follow the run through to its conclusion and inspect the results.

Opening a PR is a delivery milestone. It does not discharge your responsibility to verify the implementation.

The only acceptable reasons to stop with outstanding work are an explicit instruction from me, a genuine
technical blocker you cannot resolve, or an action requiring authority you do not have. Ask for any missing
authorisation as soon as you identify the need. Exhaust available alternatives and continue independent work
while you wait.

Time spent, implementation complexity, passing most tests and having already made substantial progress are
never reasons to stop.

## Report the evidence

Include a concise account of what you actually exercised, in which environment, and what you observed.
Include reproducible verification evidence in the PR description.

Clearly distinguish verified outcomes, outstanding work and genuine blockers. Never describe a task as complete
while an acceptance criterion remains unmet or unverified.

# How I want code written

This applies in every repository. A repository's own AGENTS.md and rules add to it; where they are looser (on
comments, on defensive checks), this file wins in my branches.

When I call work a spike, prototype or POC, only correctness and the spec matter. Skip this coding guide for that work.

Under `$pstack:poteto-mode`, pstack's workflow outranks the workflow sections here. See the last section.

Good code here is code that reaches its goal as simply as possible, with an abstraction only where it is justified.
The less code the better, but never at the cost of correctness, performance or clarity. The target is code a
principal engineer would write first time.

## Before writing code: show me the shape

For a new feature, a refactor, or anything you expect to pass about 150 lines, show me the shape before you write it.
An approved plan counts as the shape.

- The files you will add or change.
- Each new type, written out in full.
- Which module owns each new piece of state.
- Each new exported function, with its signature.
- A line estimate, with a comparable piece of existing code to back it. Size it by how hard the concept is, not how
  long the ticket is. Most features here build on systems that already exist and should be small.

If the build runs past the estimate, the design is wrong. Stop and rethink the design. Don't justify the size, and
don't compress the code to fit the number.

## Principles

### 1. Every layer earns its place

Add a function, file, service, component or type only when it has a real job of its own. A function used once, whose
signature is about as long as its body, gets inlined. A file whose only job is to wrap or re-export other things gets
deleted. A component that only renders another component gets merged into it. A shallow module made of many small
files gets folded into one module.

```ts
// Bad: a wrapper with one caller
function playlistEntry(song: Song, position: number) {
  return { songId: song.id, position };
}

// Good: inline it at the call site
const entry = { songId: song.id, position };
```

When a wrapper adds behaviour to a dependency, move the behaviour into the dependency. Don't wrap it.

```ts
// Bad: every caller wraps the file store to handle missing files
async function readBytes(store: FileStore, path: string): Promise<Uint8Array> {
  const response = await store.readFile(path);
  if (response.status === 404) {
    throw new Error("file not found");
  }
  return new Uint8Array(await response.arrayBuffer());
}

// Good: store.readFile throws on missing files and returns the bytes itself
const bytes = await store.readFile(path);
```

### 2. Trust what we own

Add no guards, runtime schemas, rechecks or narrowed types for data our own code writes and reads. Writers and readers
change together and share one type. Check data only where it enters from outside: user input, third-party APIs,
files that people upload.

- No Zod schemas on our own saved state, and no backfilled defaults for old saved shapes.
- No column validation on bundles our own converter produces.
- No `catch` that exists "just in case".
- No `Pick<...>` return type whose only job is to hide methods from a caller.
- No handling for rare infrastructure edge cases that haven't happened, when the handling needs new machinery.
- No deploy-time or runtime guard for a missing config value: populate the config.
- No read-side alias for a renamed persisted key: migrate the stored data once.

"Prevents misuse" is not a reason.

### 3. One owner per piece of state

Before you add a field, set, map, cache or event, check whether existing state already answers the question. If it
does, use it, even when the meaning differs slightly, as long as the difference is harmless.

```ts
// Bad: a second tracker next to the one that already exists
private downloads = new Map<FileId, Download>();
private downloadingIds = new Set<FileId>();

// Good: read the existing map
const isDownloading = this.downloads.has(fileId);
```

Watch for state copied into a second place and kept in sync by hand: a workspace re-tracking what its client already
holds, three variables for one "selected thread", two hooks that both supply the same list, one request reading the
same queue twice.

### 4. Reuse and change what exists

- Reuse an existing field before adding a new one. For example, count gift orders in `orderCount` when the
  caller only needs the total.
- Merge functions that do the same thing under different names. Merge routes or pages that are identical.
- When code needs data an interface doesn't pass, change the interface, even in a shared package. Don't recover the
  data by matching object identity, assuming event order, or adding a side channel.

```ts
// Bad: two copies of the same function
function addOptionalPrices(a?: number, b?: number) { ... }
function addOptionalWeights(a?: number, b?: number) { ... }

// Good: one function
function addOptionalValues(a?: number, b?: number) { ... }
```

### 5. Expose data directly

Prefer a readonly property over getter methods. Give events a payload that says what changed.

```ts
// Bad
findDownload(fileId: FileId): Download | null;
findDownloadFailure(fileId: FileId): string | null;
onChange(listener: () => void): void;

// Good
readonly downloads: ReadonlyMap<FileId, Download>;
onChange(listener: (change: DownloadChange) => void): void;
```

Use the existing rich domain model directly. Don't build view models, adapters or intermediate diff types on top of
it unless a consumer really needs a different shape.

### 6. Build only what was asked for

Add no option, field, mode, optimisation or extension point that nothing uses yet. If a capability costs code and
nobody uses it today, leave it out. Examples include change detection to skip a write, an unused `priority` field
and an export command nobody asked for. Not using a feature a framework offers is fine.

When a metric is the goal, improve the thing the metric measures. Don't game the metric.

### 7. Smaller means a simpler design, not denser lines

When code needs to shrink, find the simpler structure. Don't golf the same structure. All of these are worse than
the longer, clearer version:

- index-arithmetic one-liners
- one handler that branches on `event.type` where two handlers would each be clear
- a boolean parameter that switches the control flow
- merged watchers
- conditions like `[null, id].includes(x)`

Losing behaviour as a side effect of a size cut is a regression. If no simpler design exists, say so and report the
honest size.

### 8. Tests in proportion

Test behaviour through the exported functions. Don't write tests just for small internal helpers. Delete tests that
only restate the template, like "renders three buttons". A test suite much longer than the code it tests is
asserting too much: for example, a 267-line suite for a 94-line file.

### 9. No comments

Write no comments in new code. That means no JSDoc, no inline notes and no comments in shader strings. Choose names
that make them unnecessary. Tool pragmas (`biome-ignore`, `@ts-expect-error`, `eslint-disable`) stay. The one
exception I allow is a one-line comment on each property of a core domain type, and only where the repository asks
for it.

### 10. Names and layout

- Name a thing after what it is, in the domain's terms, such as `MAX_DOWNLOAD_SIZE`, `DownloadStatus` or
  `cancelDownload`. Don't name it after where it is used or what it used to be.
- Use one name per concept across files, props, events and test ids. Use the domain's capitalisation, such as `HTTP`.
- Brace every `if`, `else` and loop body.
- Declare a function above its first caller, so a file reads from top to bottom.
- Export only what another file imports.

## Before you tell me non-spike work is done

1. Run the `simplicity-reviewer` agent in a fresh context on the change. Give it only the base ref, your line estimate, and one sentence
   on what the change is for. Don't give it your reasoning for the design. If the client has no agent selector,
   ask the fresh subagent to follow `~/.codex/agents/simplicity-reviewer.toml`.
2. Apply every cut it proposes that keeps behaviour the same. List any you skipped, with the reason.
3. Report the net source lines (`npx cloc`) against your estimate.

Do this before you first present a finished change and before you raise a PR. Don't do it between rounds while I'm
refining. When you fix review findings from anyone, aim for the simplest end result: less code, fewer conditionals.
Never use a review as a reason to add guards, edge-case handling, comments or tests back in.

## Under `$pstack:poteto-mode`

When the user invokes this mode, follow the matching pstack playbook, including its delegation, approval and verification steps, even for small changes. These replace the two workflow sections above. The coding principles and personal rules still apply. Rule 5 governs completion regardless of which playbook is active. Completing every step of a playbook does not establish that the task is complete.

- For explicit `$pstack:<name>` requests, read the named skill at `~/.codex/pstack/marketplace/plugins/pstack/skills/<name>/SKILL.md` if the client did not load it.
- Stay in the lead. Follow the bundled Codex adapter and `~/.codex/pstack/pstack-models.md` for each delegated role.
- Use `simplicity-reviewer` for `/deslop`.
- Leave work uncommitted only when I've said it is part of a refinement batch (`/iterate-and-refine`).
