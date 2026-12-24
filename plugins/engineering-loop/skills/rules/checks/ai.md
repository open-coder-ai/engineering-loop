# Checks: ai

Applies when a task changes a product that calls a model: a prompt, the code that sends it or reads the answer, an
evaluation set, the model or its settings, or what a model's output is allowed to do.

Sources, read 2026-11-27, OWASP 2026-12-24: OWASP Top 10 for LLM Applications 2026 (LLM01 Prompt Injection, LLM02
Sensitive Information Disclosure, LLM10 Improper Output Handling, LLM03 Excessive Agency, LLM06 Unbounded
Consumption); NIST AI 600-1,
Artificial Intelligence Risk Management Framework: Generative Artificial Intelligence Profile, July 2024 (2.2
Confabulation, 2.4 Data Privacy, 2.12 Value Chain and Component Integration, A.1.4 Pre-Deployment Testing).

## Plan
- List each model call: where its prompt lives, where its model name is configured, which inputs are untrusted, the
  form of the answer and how it is validated, and a limit on tokens or cost per call and per run.
- Say what happens on a refusal, a timeout, a rate limit and a malformed answer, and what code decides and what the
  model decides.
- A model that can call tools: name each tool, what it can reach and which actions need a person's confirmation;
  apply the Rule of Two to it (LLM03).
- Say where the evaluation set lives, the command that runs it and the pass line.

## Tests
- The unit suite never calls a live model: a stand-in sits at the client boundary.
- Cases for a malformed, an empty and a refused answer, and for a timeout.
- A case where untrusted text carries an instruction and the product does not act on it (LLM01).
- No assertion on an exact model sentence, only on the checked form or its fields.
- The evaluation set is a file of cases, expected results and a pass line, run by its own command outside the unit suite.

## Code
- Prompts live in files, not in string literals. The model name comes from configuration and names one version, or
  the provider's documented stable alias with the choice recorded (NIST 2.12).
- Parse the answer against a schema or type and reject it on failure; never pass it raw to a command, a query, a
  path or markup (LLM10).
- A tool the model can call is limited to what the task needs, acts with the signed-in user's permission, and asks a
  person before an action that cannot be undone (LLM03).
- A timeout on every call, retries limited to a stated maximum with a growing wait, and a cap on output length and
  on loop turns (LLM06).
- No secret and no personal data in a prompt or a log; log the model name, token counts and outcome, not the text
  (LLM02; NIST 2.4).

## Review
- Flag: a prompt changed with no evaluation case changed or cited; an evaluation's pass line lowered, which is
  weakening a test; a test asserting an exact model sentence.
- Flag: a model name written in code, or a floating alias such as `latest` with no recorded choice; untrusted text
  joined into the instruction itself; a call with no timeout or token cap; retries with no stated maximum or wait.
- Flag: output used as a command, query, path, URL or markup without validation, or trusted as correct when it was
  only parsed (NIST 2.2); a tool that can write, send or delete with no confirmation; a secret or personal data in a
  prompt or a log.

## Verify
- Run the evaluation command for real when its key is present, and record the model name, the date, passes out of
  total and the tokens reported (NIST A.1.4); otherwise record that it was not run and why.
- Run the refused, malformed and injected-instruction cases and record the results.
- Search the diff and the test output for key values and the personal data the tests use; record that none appears.
