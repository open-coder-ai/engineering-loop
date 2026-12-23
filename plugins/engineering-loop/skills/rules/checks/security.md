# Checks: security

Applies when a task touches sign-in or permissions, secrets or keys, data from outside the program used in a query,
command, path, template or redirect, cryptography, or anything that parses untrusted files.

Sources, read 2026-12-23: OWASP cheat sheets (SSRF, JWT, File Upload), API3:2023, race conditions; CWE-367.

## Plan
- Name what is being protected, who may reach it, and who must not.
- For each input from outside: where it enters, where it is validated, and every place it is used.
- Say where each secret comes from at run time. None is written in code, tests, logs or the specs repo.

## Tests
- For each protected action: a caller with no sign-in, one with the wrong permission, and one acting on another
  user's item, each refused.
- For each outside input reaching a query, command, path or template: a value built to break out of it, handled as data.
- A secret or token never appears in a log line or an error message the test can read.

## Code
- Check permission on the server side, for the specific item, before the action; never rely on the caller hiding a control.
- Outside input reaches a query as a parameter, a command as an argument list, a path after normalising and
  checking it stays inside the allowed folder, a page as escaped text.
- Use the platform's or a maintained library's cryptography and comparison functions; never write one.
- Compare secrets in constant time. Generate tokens with the cryptographic random source.
- Fail closed: an error in a permission check refuses.

## Review
- Flag: an action reachable without the permission check the others have; a check on the identifier in the request
  rather than the signed-in user; input concatenated into a query, command, path, template or redirect target.
- Flag: a secret in code, a test fixture, a log or an error; a weakened or disabled certificate or signature check;
  a new parser of untrusted files with no size or depth limit; deserialising untrusted data into objects.
- Flag: a server fetch of an outside URL that can reach internal addresses, even by redirect; an allowlist without redirects passes.
- Flag: money, stock, limits or one-time codes checked, then changed separately; one atomic update or lock passes.
- Flag: request fields copied in that the caller must not set (price, role, owner, status); an allowed-field list passes.
- Flag: a token choosing its algorithm, key source or issuer; an upload trusted by name or `Content-Type` alone.

## Verify
- Run the refused cases for real and record the refusals.
- Search the diff and the test output for the secret values used in tests; record that none appears.
