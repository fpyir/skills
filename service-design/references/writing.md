# Write or refactor a service

## Start from the operation

Trace a real caller from input to observable result. Identify who owns the state, which rule must
hold across all callers and how the caller will use each outcome. Check the existing interface
before adding a method. A new screen that shows overdue loans probably needs a filter.

For a refactor, run the existing tests first. Capture a representative example through the public
entry point. Record results, persisted changes, emitted work and errors. Compare against the base
revision if the working tree already contains changes. Distinguish existing failures from regressions.

## Make the change

1. Pick the smallest owner. A new method on an existing service rarely requires moving the package.
   An exported helper that writes a table or decides a domain rule belongs with the owner.
2. Write the public contract first, following [module conventions](module-conventions.md). For entity
   operations use [domain methods](domain-methods.md). Check that the signature describes the job
   without exposing how a particular caller presents the result.
3. Decide which outcomes the caller expects and which failures deserve a domain error. Put the
   invariant in the service even when a UI already disables the corresponding action.
4. Follow [dependencies and construction](dependencies-and-construction.md). For persistent state,
   trace all writers and apply [data access](data-access.md), including writes through dependencies.
5. Implement through the public factory. Update the typed stub and test the observable behaviour.
   Check that the package exposes only the parts a consumer needs.
6. [Update callers](using.md) in the same change. Search for the old symbol and import path in code,
   tests, scripts, package exports and configuration. Remove superseded entry points and wrappers.

## Migrating in place

Move the behaviour while the old tests still describe it. Change imports and call signatures first.
Once those tests pass, reorganise them around the new public operations. For every guarantee now
owned by the caller, exercise it there. Preserve coverage when deleting a helper or splitting a method.

When a second service writes the selected owner's table, replace that write with an operation on
the owner. If a dependency lacks a necessary operation, add the smallest coherent method. Keep
unrelated internals in place. Resolve a dependency cycle before wiring it. Surface any ownership
decision that requires a broader product or architectural change.

Check production callers, package consumers and dynamic entry points before dropping an operation
that appears unused. A published API may have consumers outside the checkout.

## Prove the result

Use the repository's actual type, lint and test commands. Include affected consumer packages.
Check the runner output for the intended suites and rerun without cache when results are stale.
Exercise the operation through its caller with real storage where applicable. Verify the response
and the resulting state, including the failure path most likely to leave a partial update.

[Review the diff](reviewing.md) against the base. Reuse evidence from the current revision. Fix
findings within scope and rerun affected checks. Report intentional behaviour changes, evidence
of parity elsewhere and any verification gaps.
