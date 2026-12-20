# Data access

## One writer

For each table identify the operation that owns its invariants. Search beyond the changed package
for updates, inserts, deletes, bulk operations, aliases and writes made by jobs or fixtures.
Keep application writes with the owner. A reservation that needs to issue a loan calls the loan
service. The reservation service doesn't insert a loan itself.

Prefer the owner's public methods for reads. A direct read across domains is a judgement call
when the interface cannot reasonably express the query. Check what it would bypass, especially
scope, visibility and mapping. Consider a batch read or grouped result first.

Keep persistence details behind the contract. A caller receives a domain value, never a query
builder, column selection or predicate. Select the needed fields and map them before returning.
Use the project's existing storage machinery. In a new service, query directly in the operation
unless a separate component owns meaningful behaviour.

## Scope every operation

When data is tenant-scoped, use the trusted tenant on reads, counts, joins, updates and deletes.
Take it from the same context on inserts. Include scope in the conflict key where uniqueness is
per tenant. Don't allow a request body to replace it. A globally unique record ID alone doesn't
establish that the caller may act on the record.

For example, a return desk can claim an outstanding loan with a conditional update.

```sql
UPDATE loans
SET returned_at = CURRENT_TIMESTAMP
WHERE branch_id = $1 AND id = $2 AND returned_at IS NULL
RETURNING id, copy_id, reader_id, due_at, returned_at
```

If no row changes, use a scoped read when the caller needs to distinguish a repeated return from
a missing loan. A loan outside the branch remains invisible. Test with a real ID from another
branch and verify the other branch's record is unchanged.

For a single-tenant collection or a truly global catalogue, omit invented tenant fields.

## Atomic operations

Keep related writes and decisions based on reads in one transaction. Use a constraint, conditional
write, lock or suitable isolation when concurrent operations could both pass the same check.
Simply wrapping a check and insert in a default transaction need not prevent duplicate loans.

For example, if recording a loan and marking a copy unavailable must succeed together, the
coordinating operation starts the transaction. The copy owner performs the state change on
that same handle. If the copy is unavailable, abort the entire operation.

```ts
return this.db.transaction(async (tx) => {
  await this.copies.checkOut(context, input.copyId, tx);
  return tx.insertLoan(context.branchId, input);
});
```

Here `insertLoan` stands for the local database client's insert operation. Use the project's
transaction API. Check that every dependent read and write uses the active handle. Exercise a
failure after the first write and verify rollback from outside the transaction.

For an operation that runs both independently and inside another service's transaction, keep
one method. In the absence of a project convention, accept an optional final transaction argument.
Reuse it or open a transaction when needed. Keep the long-lived client on the instance.

```ts
async checkOut(context: BranchContext, id: CopyId, tx?: Transaction) {
  const run = (active: Transaction) => this.markAvailableCopyOnLoan(active, context, id);
  return tx ? run(tx) : this.db.transaction(run);
}
```

Only expose this argument for actual composition. Honour an existing unit of work when provided.

Avoid holding database locks across a remote call. If a flow must commit before the call and
finish afterwards, condition each transition on the state it expects. Account for partial failure
and retries explicitly. A database rollback cannot undo a notification already sent.

## Stable traversal

A unique tie-breaker resolves equal sort values for a fixed set. It cannot prevent offsets from
shifting when rows leave the result. A job returning every outstanding loan would skip records if
it advanced the offset after each batch. Traverse by an immutable key, capture a snapshot of IDs,
or repeatedly consume the first page when every successful batch removes its matches.
