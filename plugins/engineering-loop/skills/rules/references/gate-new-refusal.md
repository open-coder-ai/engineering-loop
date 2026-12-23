# The bar for a new refusal

A refusal is a gate rule or a blocking check. One that fires on correct work costs more than the mistake it stops, so a
proposal to add one (from a `retro` row or anywhere else) must:
- name the wrong action it stops, in one line;
- add, in its plan item, one case where it fires and one near-identical correct case that passes. For a gate rule the
  place for both is the differential corpus under `tests/gate_differential`;
- name its class, by the EL-G1 record's definitions: A, a security boundary (it must hold when the agent is wrong,
  steered by text it read, or disagrees); B, an honest-mistake guard (a cooperating agent's process, format, scope or
  hygiene slip); C, bookkeeping that refuses nothing, a duplicate of another layer, or dead. A B or C proposal is
  instruction text, not code;
- for B, bring the measured compliance number that shows the instruction alone fails, not a guess;
- for A, say why a check of state outside the session (a run step, a git hook, CI, a server setting, the OS) cannot do
  it, before any command-reading code is added.

No new command-spelling parser is added to the pre-tool gate: a boundary goes outside the session.

A proposal that cannot name a near-identical correct case is not ready: it is not built, and the `retro` skill says so.
