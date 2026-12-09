# Checks: docs

Applies when a task changes what a reader is told: a README, user or API documentation, a changelog, help text,
examples, or behaviour that existing documentation describes.

## Plan
- List every document that describes the behaviour being changed, by path. Search for the old behaviour's words.
- Say whether the change needs a changelog entry and a migration note for existing users.

## Tests
- Every command or code example added or changed is run, and its shown output is the real output.

## Code
- Change the documentation in the same task as the behaviour, not after.
- State what the reader can do and what will happen; give the exact command, value or path.
- Remove what is no longer true rather than adding a note beside it.

## Review
- Flag: a document still describing the old behaviour; an example that cannot run as written; an option documented
  but not implemented, or implemented but not documented; a claim of support, speed or safety with nothing behind it.

## Verify
- Follow the changed instructions from a clean state exactly as written and record where they stop working.
- Report with these words only: changed locally, verified locally, pushed, still blocked. Each is backed by a
  record (a diff, a run, a commit, a named blocker).
