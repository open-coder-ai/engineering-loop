# Roadmap

Where the loop is heading, as of `main` at plugin 0.12.10. Nothing here has a date, and a later item may change or be
dropped. For what exists now, see the [Changelog](../CHANGELOG.md); no version has been tagged or released.

## In review

Open pull requests:

- #81: import Spec Kit, OpenSpec and BMAD specs as project intake. It will ship marked experimental. Until it
  merges, the loop cannot import those specs.
- #92: the project driver runs the guard scan at merge, on every commit of an item, with `Guard scan: report |
  enforce | off` and `Guard scan required: yes | no` in the preflight.

## Next

- Grade findings as blocker, major or minor, in Conventional Comments form, behind a setting that is off by default.
- Write specs in EARS wording, with MUST, SHOULD and MAY and Given, When, Then examples, behind a setting that is off
  by default.
- Write decisions in the MADR form.
- Run the repository's new workflows on GitHub and fix what that shows; they are written but have not run there yet.
- Keep files under 250 lines: new files already obey, and the large scripts are split one at a time.
- Small fixes found in the dry runs: clean up a discarded verifier checkout, correct a judge prompt in the run
  script, and stop a stage row listing an agent as both run and skipped.

## Later / under consideration

- Run the guardrail scan inside a session and feed it into fix rounds; choose guardrail packs at intake.
- Run a live dry run with the guardrails on, first reporting only, then enforcing.
- Java and accessibility packs.
- Review existing names and status words against common conventions.
- The standards marked as not yet built in [Standards](STANDARDS.md): SARIF export, an unsigned attestation of the
  verify record, Conventional Commits, check packs that cite OWASP and WCAG, design tokens and JUnit XML.
- Guided intake for the idea stage.
- A showcase: a real app built end to end by the project driver, with its project folder, status file and one final
  pull request.
- A worktree per item.

## Not planned

[Standards](STANDARDS.md) lists what the loop deliberately does not use, with a reason for each.
