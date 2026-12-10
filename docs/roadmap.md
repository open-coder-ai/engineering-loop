# Roadmap

Where the loop is heading, as of `main`. Nothing here has a date, and a later item may change or be
dropped. For what exists now, see the [Changelog](../CHANGELOG.md); no version has been released (one baseline tag, `driver-baseline-2026-12-04`, exists).

## In review

Open pull requests are listed on GitHub; nothing in them is on `main` yet. #81 (import Spec Kit, OpenSpec and BMAD
specs as project intake, marked experimental) and #92 (the project run step runs the guard scan on every commit of an
item) have merged, and so has #341 (the loop writes Conventional Commits subjects).

## Next

- Grade findings as blocker, major or minor, in Conventional Comments form, behind a setting that is off by default.
- Write specs in EARS wording, with MUST, SHOULD and MAY and Given, When, Then examples, behind a setting that is off
  by default.
- Write decisions in the MADR form.
- Run the Release workflow once and fix what that shows: the owner starts it by hand, and it has not run. The other
  workflows have run on GitHub.
- Keep new files under 250 lines and split the large scripts one at a time. No test enforces the limit, and 47 of the 94
  `.py` files in `plugins/engineering-loop/scripts/` are over it.
- Small fixes found in the dry runs: clean up a discarded verifier checkout, correct a judge prompt in the run
  script, and stop a stage row listing an agent as both run and skipped.

## Later / under consideration

- Run the guardrail scan inside a session and feed it into fix rounds; choose guardrail packs at intake.
- Run a live dry run with the guardrails on, first reporting only, then enforcing.
- Java and accessibility packs.
- Review existing names and status words against common conventions.
- The standards marked as not yet built in [Standards](STANDARDS.md): SARIF export, an unsigned attestation of the
  verify record, check packs that cite OWASP ASVS and WCAG, and JUnit XML. Design tokens are checked for shape only.
- Guided intake for the idea stage.
- A showcase: a real app built end to end by the lead agent and the run step, with its project folder, status file and one final
  pull request.
- A worktree per item.

## Not planned

[Standards](STANDARDS.md) lists what the loop deliberately does not use, with a reason for each.
