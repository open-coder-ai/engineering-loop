# Intake step 3: design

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
