# Checks: dependencies

Applies when a task adds, removes or changes the version of a library, tool, base image or external service.

Source, read 2026-12-23: pip (`pip install`) and npm (scope) docs.

## Plan
- Say why existing code or an existing dependency cannot do it.
- Name the package exactly, its source, its licence, and when it was last released.
- A new dependency family or a new external service is architectural: mark it. A repo with a dependency allowlist
  needs a person: put it in the guardrail forecast.
- Say what the code does when the dependency or service is unavailable.

## Tests
- The behaviour the dependency provides is tested through this repo's own code, so replacing it later breaks a test.
- A call to an external service is tested for timeout and for an error response.

## Code
- Confirm the package exists under that exact name at the official registry, and that it installs.
- Pin the version and update the lockfile in the same commit.
- Use the smallest surface: import what is used; do not add a framework for one function.
- Remove a dependency the change makes unused.

## Review
- Flag: a name that is close to a well-known package but not it; a package with no releases for years or a single
  recent one; an install script that runs code; a licence the repo does not already accept.
- Flag: a version range where the repo pins; a lockfile that does not match the manifest; a dependency added and not used.
- Flag: a private package a public registry could answer (`--extra-index-url`; an unowned scope with no registry); a sole private index passes.

## Verify
- Install from a clean state with the lockfile and record that it succeeds.
- Run the repo's dependency audit command where it has one and record the result.
