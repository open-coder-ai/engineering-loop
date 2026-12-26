# Who builds, and why

`/engineering-loop:run` says in one line who will build, before it builds.

- **A small, clear task:** the small model. Small means at most 3 points and 5 files, and nothing that touches what
  others build on, stored data, security or packages.
- **Everything else:** the middle model.
- **A model you name** (`--model-write`, or the settings file's Models line) is used instead. The large model only that
  way.

If your session already runs the model, it builds the change itself; if not, one helper on that model does. In agents
other than Claude Code, your session's own model builds.

## Why

We took 6 real tasks from our own repositories on which a small model had said "done" and was wrong, and checked each
result against tests the builder did not see. They were run on 2026-12-23 and 2026-12-24. Our own runs, not published.

| Who did the work | Fully right, of 6 | US dollars a task |
|---|---|---|
| The small model alone (two runs a task) | 0 | about 0.4 |
| The small model builds, small helpers check | 1 at best | about 0.5 to 0.8 |
| The small model builds, the middle model checks once, the small one repairs | 3 | about 1.0 |
| The middle model alone | 4 (a fifth was right, but over the time limit) | 0.79 |
| The large model alone | 6 | 2.61 |

Read this with care.

- The 6 tasks were **picked because** the small model had failed on them twice and the large one had been right once.
  So the 0 and the 6 come from the picking. Only the rows between them say something.
- The last two rows are one run a task.
- The prices are list prices.
- These runs compared models and ways of checking before this version was built. **This version's own cost and time are
  not measured.**

On two small, clear tasks the small model was right too. It cost 0.010 dollars against the middle model's 0.097 on
one, and 0.104 against 0.352 on the other. Our own runs, not published.

So more helpers did not make a small model's work right; the right builder did. For hard tasks the middle model is
**not** as good as the large one. It is cheaper.
