# Models

Read this before you start the first agent of a session. The plugin dictates no model: every agent file says
`model: inherit`. The user may choose a model for each of three groups of sub-agents, named by the kind of work:
- **explore**: explorer-agent (reads and describes).
- **write**: planner-agent, test-author-agent, implementer-agent, builder-agent (produce the plan, tests and code).
- **review**: spec-critic-agent, plan-reviewer-agent, plan-challenger-agent, reviewer-agent, security-reviewer-agent, close-security-reviewer-agent, verifier-agent, backlog-challenger-agent, design-reviewer-agent, runs-on-reviewer-agent
  (judge work they did not produce).

For each group the value is, in this order: a flag on this run (`--model-explore`, `--model-write`,
`--model-review`, or `--model-agents` for all three), else the group's value in the settings file's "Models" line,
else `inherit`. A value is whatever the tool calls its models (in Claude Code: `haiku`, `sonnet`, `opus`, or a full model id); pass
it through and never check it against a list.
- `inherit`: start the sub-agent without naming a model, so it uses the session's model.
- Any other value: pass it as the model when starting each sub-agent of that group, in whatever way the tool offers
  (in Claude Code, the model parameter of the sub-agent call).
- Where the tool cannot start a sub-agent on a different model, or you use the fresh-session fallback, start the
  fresh session with that model if the tool allows it. Otherwise carry on with the session's model and record that
  the choice could not be applied. Never stop a run because a model choice could not be applied.
- **The orchestrator agent's model is the session's model.** A skill cannot change the model of the session that
  is running it. The user chooses it in their own tool before invoking the loop (in Claude Code, `/model`, or
  `--model` when starting it).
