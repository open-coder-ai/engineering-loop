# Intake, steps 1 to 6: the split's documents

1. **The idea.** Goal, users, goals G1..., what is not being done: `brief.md`.
2. **Feasibility.** Find what could change the design; run those tests now with the person and record each result
   (preflight "Feasibility tests done at intake"). A test whose result could change the design is not a feature.
   A test that needs the chosen stack or runtime runs after step 4.
3. **Design (only when a person operates a screen).** Ask once whether the project has screens; "no" skips the
   step and writes nothing (no `design.md`, no `Screens:` line in a feature file). Otherwise guide the person through
   `project-design.md`, in batches, one recommendation with every question, in this order: who does what (from the
   brief's Users) → the screen list → the flows → each screen's layout, controls, states and wording → the visual
   language (ask first for an existing design system or brand) → write `design.md` → write one mock per screen in
   `design/` (static, self-contained: no script, no event-handler attribute, no external address) → the person opens
   the mocks in a browser and says what to change → revise until they accept. If they ask to use a design skill of
   their own tool for the drafts, you may; the files and their format stay the template's. Then: each screen gets
   a human check in step 6, each feature with Areas `ui` names its `Screens:`, and a choice the person
   settles goes to `decisions.md`, which step 4 continues. How a screen looks is a human check; the loop checks only
   structure.
4. **Stack and where it runs.** Every choice the rules call architectural, plus the security model and the allowed
   dependencies, each with a reason: `decisions.md`. Walk the Stack parts in the order of the template's comment (the UI
   framework follows the screens designed in step 3), then fill `## Runs on` or its `none:` line. What it needs becomes human checks (6), `infra` features (7) and key names (8).
   It records where the project runs; the loop deploys nothing.
4a. **Shared contracts (optional).** After the decisions, ask once whether two or more features will build, call or
   read the same data entity or interface (an endpoint, a function, a command, an event, a file format). "No" skips
   the step and writes nothing (no `contracts.md`, no `Contracts:` line in a feature file). Otherwise fill
   `project-contracts.md` as `contracts.md`: only what two or more features share goes in; a detail one feature owns
   alone stays that feature's. Each contract has an example of its input, output and errors, and none contradicts a
   decision (one that does is changed here, with the person). A machine-readable description goes in `contracts/`
   and `contracts.md` names it. Each feature that builds or uses a contract gets a `Contracts:` line (a feature
   with Areas `api` or `data` always has it; `none` is an answer); the feature that builds one is the one named in
   the table.
5. **Rules.** Standing rules, each naming how it is enforced, sensitive paths, paths the loop must not change, any
   project check packs: `rules.md`, `checks/`. Then, for each quality a goal cares about (speed, size, accuracy,
   cost, availability), ask for a number with its unit or for "no target"; a word like "fast" is not an answer.
   A number becomes a row of `rules.md`'s `## Quality targets` and a rule that holds it; "no target" becomes a row
   with Rule `none` and a decision with the person's reason. Do not move on while a quality a goal states has no
   number, rule or decision.
6. **Human checks.** Everything only a person can do: `human-checks.md`, each tied to its features; with a design, one
   per screen, tied to the features that build it.

Next: step 7, read `intake-features.md` now.
