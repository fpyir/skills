# Use a service

Read [dependencies and construction](dependencies-and-construction.md). Open the public contract,
its error definitions and the caller's existing authentication and error handling. Look up actual
imports in the package exports. A caller should need no private files to perform an operation.

## Trace one call

1. Authenticate and check access at the established boundary. Validate untrusted input there.
   Pass the trusted scope and actor when required. Keep policy about the domain inside its owner.
2. Construct or obtain the service once for this flow. Reuse it in helpers. Pass the values the
   method asks for, including any transaction the caller must share.
3. Pick the operation by its contract. See [domain methods](domain-methods.md) for optional reads,
   filters, paging and commands. Use the method's result directly.
4. Translate the result to the caller's protocol. Let unexpected failures reach the normal handler.
   Catch a specific error only when this caller has distinct behaviour for that code.

For example, a return desk accepts a scanned loan ID. Its session determines the branch. The
service decides whether the loan can be returned. A second return may be an expected outcome.

```ts
export async function scanReturn(request: Request) {
  const context = await requireLibrarian(request);
  const loanId = parseLoanId(await request.json());
  const loans = createLoanService(db);
  const result = await loans.returnLoan(context, loanId);
  return Response.json(result);
}
```

A scheduled reminder job uses the same read contract. Page through matching loans in each
authorised branch. Don't load all rows and filter them in the job. If the job changes the set
as it goes, use the stable traversal described in [data access](data-access.md).

## When the interface seems too small

Display checks never grant access. Enforce the lending limit inside the borrowing operation so
concurrent requests can't both pass a caller's check and then insert a loan.

For a missing capability, [change the owner](writing.md) if the task includes it. Otherwise identify
the missing operation. Avoid reaching into a service's SQL, private constants or implementation.

## Test the boundary

Use the service stub at the caller's normal injection point. For inline factories, substitute the
factory in the caller test. Verify the caller's contribution, such as rejecting malformed input,
passing the authenticated branch or translating a known error. Exercise the actual route or job
with the real service as well. Check both the response and the persisted effect when it writes.
