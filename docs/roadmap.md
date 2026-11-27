# Roadmap

What is built, what is in review, what is approved and what is only proposed. Status as of 2026-11-27, with `main`
at plugin 0.12.7. It lists approved plans and clearly marks proposals; a proposal is not a commitment, and nothing
here has a date. Version history is in the [Changelog](../CHANGELOG.md).

## Built

The single-feature loop, the dry run, project mode with its driver, approval by hash, preflight and the final
record, the gate and its optional git hooks, check packs, and packaging for eleven agents. The six live project
dry runs and the fixes they led to are in [Compatibility](compatibility.md). No version has been tagged or
released.

## In review

Open pull requests, built and under review:

| Work | Pull request |
| --- | --- |
| Refuse an agent's writes to the loop's own state files (the run's status and log) | #82 |
| Import Spec Kit, OpenSpec and BMAD specs as project intake. Ships marked **experimental** | #81 |
| A guardrail scan and the first pack of guardrails, as data in the plugin | #87 |

Until #81 merges, the loop cannot import those specs, and these pages do not describe it as doing so.

## Approved, not started

| Work | Notes |
| --- | --- |
| The driver runs the guardrail scan at merge and refuses on a blocker | Waits on #82 and #87 |
| Findings graded blocker, major, minor, in Conventional Comments form | A trial: behind a setting, off by default, compared against today's blocking and non-blocking pair in one dry-run case before it becomes the default |
| Specs in EARS wording with MUST, SHOULD and MAY, and Given, When, Then examples | The same trial rule. After the findings work |
| Decisions written in the MADR form | After the findings work |
| Repository workflows: CodeQL, OpenSSF Scorecard, a security scan and a sign-off check | One at a time; each meets the repo's workflow rules, including pinned actions and least permissions |
| No file over 250 lines | New files obey now, tests included. A check holds the list of files already over, and it may only shrink. The large scripts are split one pull request each, moves only, the existing tests last |
| Run 6 leftovers | Clean a discarded verifier checkout; fix the run script's judge prompt; stop a stage row listing an agent as both run and skipped; a reviewer check for test strength |

## Proposed

Not approved. Any of these may change or be dropped.

- The guardrail scan inside the session, feeding fix rounds; intake that picks guardrail packs; the hook's refusals
  named as a prevent pack; a guarded live dry run, first report-only, then enforcing.
- Java and accessibility packs, rewritten for the loop or run through an adapter.
- An audit of existing names and status words against common conventions; the maintainer would pick any renames.
- The standards listed as "proposed" in [Standards](STANDARDS.md): SARIF export, an unsigned attestation of the
  verify record, Conventional Commits, check packs citing OWASP and WCAG, design tokens, JUnit XML.
- Guided intake for the idea stage, in packages.
- A showcase: a real app built end to end by the project driver, with its project folder, status file and one final
  pull request.
- A worktree per item, as the last step of the runner plan.

## Not planned

[Standards](STANDARDS.md) lists what the loop deliberately does not use, with a reason for each.
