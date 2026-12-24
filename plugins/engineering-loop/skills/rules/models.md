# Models

Read this before you start the first agent of a session. The plugin dictates no model: every agent file says
`model: inherit`. The person chooses a model for each of four groups: three groups of sub-agents, named by the kind of work, and the lead:
- **explore**: explorer-agent (reads and describes).
- **write**: planner-agent, test-author-agent, implementer-agent, builder-agent, writer-agent (produce the plan, tests, code and the quick path's brief).
- **review**: spec-critic-agent, critic-agent, plan-reviewer-agent, plan-challenger-agent, reviewer-agent, security-reviewer-agent, close-security-reviewer-agent, verifier-agent, backlog-challenger-agent, design-reviewer-agent, runs-on-reviewer-agent, attacker-agent, free-reader-agent
  (judge work they did not produce).
- **Sub-agents that carry no RUN-LOG line** (the hook records only the named agents above) take a group by what they
  do: naming, plan and progress agents and the run summary, finish-report and next-command agents are **explore**; the
  agent that judges a feature or a finish independently is **review**. They are started with that group's model like
  every other agent.
- **lead**: every item or feature session, the orchestrator agent and the lead (the sessions that run the stages and
  start the sub-agents above).

**The choice is mandatory.** The plugin has no default model and never falls back to `inherit`: a run does not start
until the person has named a model for every one of the four groups. You may show a recommendation (the tier rule: a
small model to explore, a mid model to write, the strongest to review and to lead), but never apply it without the
person's answer. The lead's model is never borrowed from another group.

For each group the person's answer is, in this order: a flag on this run (`--model-explore`, `--model-write`,
`--model-review`, `--model-lead`, or `--model-agents` for explore, write and review only, never for lead; a group's own
flag beats `--model-agents`), else the group's value
in the settings file's "Models" line, else the run's recorded answer (`run_models.py show`, or a project's `status.json`; a resumed run). A flag counts as the person's
explicit answer. A value is whatever the tool calls its models (in Claude Code: `haiku`, `sonnet`, `opus`, or a full
model id); pass it through and never check it against a list. `inherit`, `unset`, `none`, `n/a`, `default`, `null` and an empty value are no answer.
- **At intake** (idea-to-pr, and run when started by hand with no answer on a flag or in the settings file) ask the
  person once, in one batch of four questions (in Claude Code, `AskUserQuestion`; record it, `question` in `run-log.md`): the model for explore/design,
  for write/code, for review and for the lead. Do not start the first agent, the first stage or the first session before the answers
  are in. Record them: for a direct run with `python "[plugin scripts path]/run_models.py" record [spec folder]
  --model-explore [x] --model-write [y] --model-review [z] --model-lead [w]`, which writes the run's own
  `.run/models.json` (a resumed run reads it with `show`; `record` checks that each value is a model name, not that the
  person gave it, so record only what they answered in the question above, never a guess: this is an instruction, not
  something the plugin enforces), and for a project on the `project_step.py start` command
  (below), which records them in the run's `status.json`. The settings file's "Models" line (`explore [x] · write [y] ·
  review [z] · lead [w]`) is the person's own to edit: an agent never edits it by hand (the one writer is `onboard.py run`, once, when it makes a
  new settings file from the models the person named at setup), and a refusal to commit or revert
  it is the gate keeping it so.
- **With no answer** (no flag, no "Models" value, no recorded answer), a resumed or headless run stops with one line:
  "no model chosen for the [group] group: the person must name one". Ask the person when one is present; with
  `--no-questions` stop. Never assume an answer.
- **Every agent start** passes the group's model: in Claude Code, the model parameter of the sub-agent call, always
  set, with no omitted parameter standing for `inherit`. The run-log hook enforces this for every agent it records: a
  call with no model (or `inherit`) is refused with the group named.
- **Headless and driver sessions.** `project_step.py start` and `resume` (and `project_run.py start` and `resume`) take the
  four flags. The driver records the answers in the run's `status.json` and refuses to start with one missing. Each
  item session is launched on the lead model (`--model`), and its prompt carries `--model-explore`, `--model-write`,
  `--model-review` and `--model-lead`, so its agents start on the person's models. A resume uses the recorded
  answer; flags given again replace it.
- Where the tool cannot start a sub-agent on a different model, or you use the fresh-session fallback, start the
  fresh session with that model if the tool allows it. Otherwise carry on with the session's model and record that
  the choice could not be applied. A choice that cannot be applied never stops a run; a choice that was never made does.
- **The lead model is the session's model.** A skill cannot change the model of the session that is running it, so
  a session the person starts by hand runs on the model they chose in their own tool (in Claude Code, `/model`, or
  `--model` when starting it): ask for the lead answer all the same, and say if it differs from the running model. The
  driver starts its item sessions on the lead model itself.
