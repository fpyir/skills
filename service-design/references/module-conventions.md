# Module conventions

## Public surface

Give one domain concept or capability a module. Name it for the thing it owns, usually a singular
noun. Use the project's naming and import conventions. For a new TypeScript project start with
this layout for a persistent service.

```text
loan_service/
  loan_service_interface.ts
  loan_service.ts
  loan_service_error.ts
  loan_service.stub.ts
  loan_service.integration.test.ts
```

The contract defines what consumers can use. The implementation exports the factory. Keep the class,
mapping, query fragments and defaults private. When a package has an exports map, give the public
files direct entries. Keep test doubles out of production imports. Avoid a barrel that mirrors those
entries. Within a single application, ordinary module imports suffice.

Keep a small service together. If the implementation becomes difficult to navigate, extract cohesive
calculations or mapping into private files. Pass the active database handle to any extracted query.
If a domain has several independent responsibilities, give each a service and share only the domain
types, common errors and pure rules they need. For example, reservations and loans can share a copy
identifier while owning different state. Each table still has one writer.

## Interface

Order the contract by dependencies, domain types and values, operation inputs and outputs, then the
service interface. A composite domain can supply the shared types from its own file. Export value
lists when consumers need the allowed values and derive the union from the list. Keep policies,
parsers, default objects and database definitions out of the interface.

```ts
export type LoanId = string & { readonly loanId: unique symbol };

export type Loan = {
  id: LoanId;
  copyId: CopyId;
  readerId: ReaderId;
  dueAt: Date;
  returnedAt: Date | null;
};

export type ReturnLoanOutput =
  | { status: "returned"; loan: Loan }
  | { status: "already_returned"; loan: Loan };

export interface ILoanService {
  findLoan(context: BranchContext, id: LoanId): Promise<Loan | null>;
  returnLoan(context: BranchContext, id: LoanId): Promise<ReturnLoanOutput>;
}
```

Here the return desk needs to distinguish a repeated scan. If both scans have the same meaning to
every caller, return the loan directly. Only introduce a result type for a distinct shape.

- Put trusted context first for scoped operations and operations that record an actor. Omit it when
  neither applies. See [dependencies and construction](dependencies-and-construction.md).
- Keep up to three required arguments positional after context. Group optional fields or a longer
  parameter list in one operation input. A shared transaction comes last when needed.
- Use domain types for inputs and results. Use distinct ID types where the project distinguishes
  identifiers. Follow [domain methods](domain-methods.md) for names and semantics.
- Expose existing in-memory state through readonly properties when callers need it. A database-backed
  lookup doesn't need a second in-memory collection.

## Errors

Represent outcomes a caller routinely branches on in the return type. Give unexpected domain
failures stable codes and actionable messages. For instance, a missing loan on a required lookup
can raise `loan_not_found`. Keep internal IDs, database details and validator output out of public
messages. Use the project's error base and its mapping to the transport where available.

For a new module, define the error and its codes together. Share a domain error when
several services mean the same thing. A service that introduces no errors needs no empty error file.

```ts
export type LoanErrorCode = "loan_not_found" | "renewal_limit_reached";

export class LoanError extends Error {
  constructor(
    readonly code: LoanErrorCode,
    message: string,
    options?: ErrorOptions,
  ) {
    super(message, options);
  }
}
```

Let failures from other services and external clients retain their identity. Translate a storage
error only when it has a specific domain meaning that callers need, such as a conflict on a known
unique constraint. Preserve the cause. A caller should never need to know the driver's error codes.

## Implementation

Place imports and shared constants first, then any shared mapping, the private class and its
[factory](dependencies-and-construction.md). Keep a selection, predicate or calculation with its
only operation. Factor out a shared rule once its meaning is common to multiple operations.
Avoid one forwarding method per database call. The public method owns the complete operation.

## Test doubles and verification

Supply a typed stub that implements the interface. Type each double from the corresponding method
so the compiler checks arguments and results. This example uses Vitest.

```ts
export class LoanServiceStub implements ILoanService {
  findLoan = vi.fn<ILoanService["findLoan"]>();
  returnLoan = vi.fn<ILoanService["returnLoan"]>();
}
```

Use the project's equivalent for other runners. A caller test supplies the outcomes it needs.
In the service's own tests instantiate the real subject through its factory. Inject stubs for
collaborators and external clients. Never replace a method on the subject to manufacture a failure.

Test database operations against a disposable instance of the actual engine. Create other domains'
records through their public operations. Use the project's test discovery conventions. Keep pure
service tests fast and separate from integration tests.

Group tests by public operation. Start with a success and the few failures that exercise distinct
rules. Give each case one scenario. If the cases keep multiplying, check whether the operation has
several jobs before splitting it. Retain every material guarantee. Control time for deadlines and
use returned identifiers to follow effects without depending on a particular generated value.
