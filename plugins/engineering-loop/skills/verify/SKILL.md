---
name: verify
description: Stage 4 of the engineering loop. A fresh verifier agent proves every requirement in spec.md against the built code by running the tests and reading the code, and writes verify.md. Use on its own to verify a branch against its spec.
argument-hint: "[spec number]"
---

# Engineering loop: verify

**Inner loop of this stage.** You, the orchestrator agent, run it. Its agent is in `agents/` beside this file: verifier agent.

Load `engineering-loop:rules` first. You are the orchestrator agent. The agents that built the code take no part here.

1. Pick the check packs for the whole branch:
   `python "${CLAUDE_SKILL_DIR}/../../scripts/select_checks.py" diff --base [where the branch left the default
   branch]` (`git merge-base HEAD [default branch]`). Start `engineering-loop:verifier-agent` with spec.md, plan.md's
   coverage table, the branch, the settings file, and the pack files it printed.
   Give it nothing from the build: no loop notes, no agent findings. It verifies **every** requirement, starting from
   the spec's wording, and runs every test command for real.
2. **Check it yourself.** Run `python "${CLAUDE_SKILL_DIR}/../../scripts/check_coverage.py" [spec-folder]` and read
   its output: a requirement missing from verify.md goes back to the same verifier agent. Then count the requirement IDs: every one has a row. Re-run the full suite yourself and compare
   with the output the verifier agent recorded. Open the tests and code lines it cites.
3. **Decide by the result, not by judgement:**
   - all pass → commit verify.md and continue to ship;
   - any fail, or a scope finding → back to the build stage with a new fix task per failed requirement (the plan's
     tasks section gains T[nn] entries), then verify again with a **fresh** verifier agent. At most two cycles;
   - "cannot tell" (only a production environment or a person could show it) → record it in verify.md and in the
     pull request body under "Not proven by the loop"; it does not block.
4. If Chock is at the repo level, run `chock check` and record the result in verify.md; a failure is a "fail".
5. Record agents, findings and cycles for the run summary.
