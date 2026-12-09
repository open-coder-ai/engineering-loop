# Decisions: [project]
<!-- Made at intake, so that no run has to ask. An ID is D and digits only. It covers every choice the rules
     skill calls architectural: public interfaces and data formats, runtime dependency families and services,
     project structure, licence. -->
| ID | Decision | Options rejected | Why | Basis |
| --- | --- | --- | --- | --- |
| D1 | [the choice] | [what was not chosen] | [why] | owner said |

## Stack
<!-- Settle these parts in this order, one recommendation and the options rejected for each: language and runtime;
     application framework; UI framework (when the project has screens); stored data; sign-in and permissions;
     model calls (when the product calls a model: provider, models, where prompts live); tests; build and
     packaging. Each part is a row here and a decision D.. above, or a row "does not apply: [reason]". -->
| Part | Choice | Fixed or swappable |
| --- | --- | --- |
| [part] | [choice] | [fixed or swappable] |

## Runs on
<!-- Where the project runs and how it ships. This records the design only: the loop deploys nothing, and every
     deploy is done by a person or by the project's own CI. One row per environment the project has (local, CI,
     staging, production: any names), the columns in any order. Who deploys is `person (H..)`, naming a check in
     human-checks.md, `CI on merge ([workflow name])`, or `none ([reason])` for an environment nobody deploys to
     (the developer's machine); a bare n/a is blocking at review. A cell that is empty, wholly a [bracketed placeholder],
     or exactly TBD, TODO, ? or - is blocking too. A project that is never deployed (a library, a
     command-line tool) deletes the table and writes the one line `none: [reason]` with the reason written in place of the brackets, not inside them. Each account, domain or
     production deploy only a person can do is a human check; each buildable part (container file, deploy
     workflow, environment configuration) is a backlog item with Areas infra; each account or key the hosting
     needs goes into preflight.md's "Keys and accounts" by name only. -->
| Environment | Hosting | Stored data there | How it is deployed | How it is rolled back | Who deploys |
| --- | --- | --- | --- | --- | --- |
| [environment] | [hosting] | [stored data there] | [how it is deployed] | [how it is rolled back] | [who deploys] |

## Allowed dependencies
[names, or none]   <!-- preflight checks these against the guardrail allowlist, where one is used -->
