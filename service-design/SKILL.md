---
name: service-design
description: Design, implement, refactor or review TypeScript application services and their callers. Use for a service method, a domain rule moving out of a handler, a route or job calling a service, or a service-layer audit. Excludes infrastructure services, UI-only work and unrelated TypeScript edits.
---

# Service design

A service owns the rules and data of a domain concept, or a capability such as sending a notification.
An HTTP handler, worker or scheduled task calls services. A function can own domain rules even if its
name doesn't end in `Service`. Trace the actual operation before deciding where it belongs.

## Establish the local rules

Read the target repository's instructions and any service standard they identify. Also read
`docs/standards/service_design.md` from the repository root if present. Follow the project's
rules, including its review scope, over the defaults here and examples in existing code.
If the project has its own service workflow, use this skill only to fill gaps.

Inspect the nearest package, a caller, an implementation and its tests where available. Identify the
actual storage, identity, error, wiring and test conventions. In a new project use the defaults below.
In an existing one adopt them within the requested change. Keep the project's tools and package
boundaries. A library lending system illustrates the rules throughout these pages.

## Choose the work

Read the relevant workflow and the pages it links for the decisions you're making. Resolve links
relative to the file containing them, even when the skill is installed globally.

- [Write or refactor](references/writing.md) when the public contract, domain behaviour or implementation changes.
- [Use a service](references/using.md) when connecting an existing operation to a caller. Start here for a caller-only change.
- [Review](references/reviewing.md) when assessing a change or auditing a service. A review request is read-only.

A change can involve more than one workflow. For example, adding a command and exposing it over
HTTP involves writing the command, wiring its caller and checking the combined diff.

## Standard

- [Module conventions](references/module-conventions.md) covers interfaces, exports, errors, stubs and tests.
- [Domain methods](references/domain-methods.md) defines the vocabulary for entity operations.
- [Data access](references/data-access.md) covers ownership, isolation, transactions and races.
- [Dependencies and construction](references/dependencies-and-construction.md) covers wiring, configuration and caller responsibilities.
