# Checks: api

Applies when a task changes something another program or module calls: an HTTP or RPC endpoint, a public function,
class or command, a message or event, or an interface description file.

## Plan
- Name every caller of the changed interface in this repo, and say whether callers outside it exist.
- State the contract: inputs with types and limits, outputs, every error the caller can receive, and what happens
  on a repeated or concurrent call.
- Say whether the change is compatible with existing callers. If it is not, it is architectural: mark it.
- State the limits: maximum size, page size, timeout. "No limit" is an answer that needs a reason.

## Tests
- One test per error the contract names, asserting what the caller sees (status, error shape, message), not that an
  internal function was called.
- Boundary values for every limit: at it, one below, one above.
- The same request sent twice gives the result the contract promises (same effect, or a stated rejection).
- A missing, empty, wrong-type and oversized value for each input.

## Code
- Validate input at the boundary, before any work or write.
- Errors keep the shape the repo already uses; nothing internal (stack trace, query, path) reaches the caller.
- A call that depends on something slow or remote has a timeout, and the failure is handled, not swallowed.
- Do not change the meaning of an existing field or status; add instead.

## Review
- Flag: an input used before it is validated; an error path that returns success; a list with no upper bound; a
  retry with no limit; a changed response that existing callers parse; a new field that leaks internal state.
- Flag: a handler that does two writes with no answer for the second one failing.

## Verify
- Call the interface for real (the test client, the command, or the running program) once on the main path and
  once on a failure path, and record the request and the response.
