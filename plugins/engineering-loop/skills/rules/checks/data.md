# Checks: data

Applies when a task changes stored data: a schema, a migration, a query, a file format the program reads back, a
cache key, or code that deletes or rewrites existing records.

## Plan
- Say what happens to the data that already exists: which rows or files change, and how many, at the size the spec
  or the repo indicates.
- Give the way back: how the change is undone, and what is lost if it is. "Cannot be undone" must be asked, not assumed.
- For a migration: can old code run against the new schema, and new code against the old, during the rollout? If
  not, split it into steps that can.
- Say whether a table or file is locked or rewritten, and for how long at real size.

## Tests
- Run the migration on data shaped like the existing data, including empty tables, nulls and duplicates, then
  assert the result, not just that it ran.
- Run it twice: the second run changes nothing and does not fail.
- A query on an empty set, one row, and more rows than one page.
- A write that fails halfway leaves the data as it was.
- A test that passes while the behaviour never ran: a task queue in eager mode, or a test transaction that never
  commits so commit callbacks never fire. Say how the test proves the code ran.

## Code
- Related writes happen in one transaction, or the code says what state a failure leaves.
- Queries take their values as parameters, never by building the text.
- A new column that existing rows lack is nullable or has a default; a backfill is a separate step.
- Deleting or rewriting records is limited by an explicit condition; no update or delete without one.

## Review
- Flag: a migration with no way back; a column dropped or renamed in the same change that stops using it; a query
  inside a loop over rows; a query on a new filter with no index and no reason; an unbounded read into memory.
- Flag: a destructive statement with no condition, or one whose condition comes from input.

## Verify
- Apply the migration to a fresh database and to one holding earlier data, and record both results.
- Where there is a way back, run it and confirm the earlier state.
