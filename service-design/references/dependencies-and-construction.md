# Dependencies and construction

## Draw the dependency direction

The caller supplies dependencies. Services receive collaborators through their interfaces and
storage or external clients through their established types. Keep module-level service instances,
environment reads and construction of other services out of the implementation.

For example, a receipt service can depend on a printer without knowing where the printer lives.

```ts
export interface IReceiptService {
  printReceipt(loan: Loan): Promise<void>;
}

class ReceiptService implements IReceiptService {
  constructor(
    private readonly printer: Printer,
    private readonly libraryName: string,
  ) {}

  async printReceipt(loan: Loan): Promise<void> {
    await this.printer.print([this.libraryName, loan.id, loan.dueAt.toISOString()]);
  }
}

export function createReceiptService(printer: Printer, libraryName: string): IReceiptService {
  return new ReceiptService(printer, libraryName);
}
```

Keep the class private and the factory synchronous. Its only job is construction. Match the
constructor order. Beyond three arguments, use one destructured object typed at the factory
boundary. Don't add a dependency container just to group parameters.

Trace dependencies transitively. If loans call reservations and reservations call loans, move
the coordination to a caller that knows both, or move a genuinely shared rule under both.
Choose according to who must guarantee the invariant. Don't solve a cycle with a delayed import.

## Lifetimes and configuration

Build the services a route, command or job needs once per flow. Pass the same instances to
helpers. Use the existing composition root or dependency injection mechanism where present.
Otherwise wire the factories at the call site. Avoid a new builder for each combination.

The caller supplies stable configuration after dependencies. Read settings that can change during
the lifetime of the service through their owner at the point of use. For example, a renewal
operation needs the current policy even if the process started before the policy changed.

Use the project's logging, clock and identifier conventions. With ordinary runtime time and
database-generated IDs, control time in tests and observe the resulting records. No extra
constructor arguments are needed solely for testing.

## Caller and service responsibilities

The caller checks access through the project's guard, parses external input once and translates
failures to its protocol. Narrow or brand IDs only after validation. A type assertion alone validates
nothing. The service enforces rules across entry points, such as whether a reader may renew a
particular loan. See [using a service](using.md) for an example.

When scope matters, pass the trusted context as a unit. Use the project's system identity for
background work. Never invent a user for a job. An operation that requires a human decision
rejects a system actor. A job spanning tenants enumerates authorised scopes and calls the scoped
operation separately for each.

A single-tenant service that doesn't record who acted may need no context at all. Capability
services can take just their actual inputs, as the receipt example does.
