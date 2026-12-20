# Review a service change

## Establish the evidence

For a diff, identify the base and the exact revision under review. Include the requested working
tree changes. For a standalone audit, state the module scope and assess current behaviour.

Follow changed operations through their public entry points, callers, implementation, storage and
tests. Read the surrounding files before citing a line. Search for symbol and path references,
including aliased imports, package exports, fixtures and indirect entry points. Check both sides
of an ownership boundary. Searching only the new module misses writes elsewhere.

Review a migrated service as a unit. For a small change in an existing module, examine the changed
behaviour and what depends on it. Distinguish a pre-existing issue from a regression. An import
edit doesn't put the rest of an unrelated package under review.

## Questions to answer

| Read | Look for evidence |
| --- | --- |
| [Module conventions](module-conventions.md) | Can a consumer use the public contract alone? Do errors and stubs match it? Which public behaviours do tests exercise? |
| [Domain methods](domain-methods.md) | Can an update bypass a command? Can a collection grow without bound? What happens on absence, ties and concurrent writes? |
| [Data access](data-access.md) | Who else writes this state? Does scope survive a bulk update or delete? Can a dependency commit independently when the outer operation fails? |
| [Dependencies and construction](dependencies-and-construction.md) | Who supplies identity, configuration and dependencies? Could two services call each other indirectly? |
| [Using a service](using.md) | Does each changed caller validate external values, choose the right operation and handle the actual outcomes? |

Apply only the relevant rules. Skip storage checks for a pure capability. Use the repository's
explicit rules when they differ from the bundled standard.

## Compare behaviour

For a refactor, compare the old and new implementations and tests. Check returned values, ordering,
writes, events, error translation, retries, effective settings and inputs supplied by callers.
Trace each removed test's guarantee to the current suite. If coverage is uncertain, reproduce the
case or deliberately break the guarantee in a disposable copy and see which test fails.

Run the relevant repository checks and exercise the changed path where possible. Confirm the intended
tests ran. Report a failed check with its observed failure and whether it also fails on the base.
Distinguish a verification blocker from a defect in the change.

## Report

Lead with the highest-impact findings. Give each one a file and line, the applicable rule (page and
heading), a concrete triggering case, its consequence and the smallest correction. Label a broken
rule as a violation. Reserve judgement findings for trade-offs with a demonstrable cost.

> **Violation** — `loans.ts:42` · Data access → Scope every operation.
> A librarian in branch A can return a loan in branch B by supplying its ID. Include the authenticated
> branch in the update predicate and exercise a cross-branch return.

State when there are no findings. Summarise checks and any unverified behaviour. In a review-only
task, leave the checkout and external review state unchanged.
