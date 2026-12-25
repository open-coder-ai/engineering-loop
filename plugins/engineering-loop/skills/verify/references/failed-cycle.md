# Verify step 6: a fail, a scope finding or a blocking row

Back to the plan stage: the planner agent is also given each failed requirement's failing output and the line it cites, so the fix task's approach names the cause; the planner agent adds one fix task per failed
requirement (sizing block, risk, approach) as the plan's last tasks, each naming that requirement alone; spec.md and its Size line stay. Then run plan step 4 (`check_coverage.py --stage plan`) on the
amended plan.md and have the plan challenger agent check only the new tasks, as the plan stage says; you write
none. Then the build stage builds them, then this whole stage again with a **fresh**
verifier agent, and record the cycle (SKILL.md step 8).
