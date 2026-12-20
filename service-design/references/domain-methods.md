# Domain methods

Choose the narrowest operation a real caller needs. A capability such as a receipt printer
can expose just `printReceipt`.

## Reading one or several by key

| Need | Method | Absence |
| --- | --- | --- |
| Required loan | `getLoan(context, id)` | Throw the domain's missing-loan error |
| Optional loan | `findLoan(context, id)` | Return `null` |
| All requested loans | `getLoans(context, ids)` | Fail if any requested ID is absent |
| Available subset | `findLoans(context, ids)` | Return only the matches |
| Another unique key | `findCopyByBarcode(context, barcode)` | Same convention for `get` and `find` |
| Most recent match | `findLatestLoan(context, input)` | Return `null` when empty |

Use the corresponding first-match operation for the earliest row. Define a deterministic order.
Return the entity itself. A screen that highlights a reader's own loans can compare reader IDs.
Don't add the viewer to a lookup just to return an `isMine` flag.

## Reading collections

Give each entity one collection read. Choose according to how its population grows.

- `listLoanPolicies(context)` returns all matches in a bounded catalogue.
- `queryLoans(context, input)` returns a page because lending history grows with use. Even a
  caller that expects just a handful of overdue loans uses the paged operation.

Add filters to the existing read instead of creating a method for every combination. For example,
the return desk and the overdue report can use the same operation.

```ts
export type QueryLoansInput = {
  readerId?: ReaderId | ReaderId[];
  dueAtBefore?: Date;
  returnedAt?: Date | null;
  offset?: number;
};

export type QueryLoansOutput = {
  rows: Loan[];
  nextOffset: number | null;
};
```

```ts
const active = await loans.queryLoans(context, { readerId, returnedAt: null });
const overdue = await loans.queryLoans(context, { returnedAt: null, dueAtBefore: now });
```

- Name filters after fields. An omitted field imposes no condition. Match `null` explicitly.
  Combine fields with AND and alternatives within a field with OR. An empty array matches nothing.
- For text fragments use a case-insensitive `Contains` suffix. Use exclusive `After` and `Before`
  time bounds and inclusive `Min` and `Max` numeric bounds. Introduce a structured expression
  only for a real need such as nested alternatives.
- Fix a sensible page size in the service. Apply scope and filters before limiting. For offset
  pagination fetch one extra row, return at most the page size and use `null` at the end.
  Keep cursor pagination where established. Follow the returned continuation to read every page.
- Define stable ordering, for example due date then unique loan ID. If callers choose the sort,
  expose a finite list of keys and keep the unique tie-breaker. For changing data see
  [stable traversal](data-access.md#stable-traversal).

## Summaries and composition

Name an aggregate for its result, such as `getOverdueLoanCount`. For a grouped result use a map
keyed by the grouping ID. A caller reading a sparse count can use `counts.get(reader.id) ?? 0`.

For a reader directory with counts, the reader service supplies the readers and the loan service
supplies counts keyed by reader ID. The caller combines them. Keep a reader decorated with
circulation statistics out of the loan service's public model.

If a domain entity genuinely includes another owner's entity, fetch those records through the
owner in a batch and combine them by ID. Avoid one call per row and assumptions about result order.

## Changing state

- `createBook` and `updateBook` return the saved entity. `deleteBook` returns no value.
  In a patch, omitted or `undefined` means leave unchanged. Explicit `null` clears a nullable value.
- A transition with its own rules gets a verb. `renewLoan` checks the renewal limit and calculates
  the new date. Exclude that date from generic edits so every renewal follows the same rules.
  Return the updated entity unless the caller needs to distinguish expected outcomes.
- `getOrCreateReader` leaves an existing match untouched. `upsertReader` applies the requested
  changes to a match. Both need an actual unique key and a concurrency-safe implementation.
- Add plural commands only when needed. Accept explicit IDs for existing records and inputs for
  creates. Apply one atomic change and return results in input order when returning entities.
  Keep the selection policy out of the write. See [data access](data-access.md).
