# Draft: who builds, and why

For `docs/`, with 0.4.0.

## The rule

- **A small change** (few files, nothing others depend on, no data, no security): the small model.
- **Everything else:** the middle model.
- **The large model:** only when you ask for it.

If your session already runs that model, it builds the change itself. If not, one helper on that model gets your
request and your project's rules.

## Why: our runs

We took 6 real tasks from our own repositories on which the small model had said "done" and was wrong. We ran them on
23 and 24 December 2026 and checked each result against tests the builder did not see.

| Who did the work | Fully right, of 6 | Price a task, US dollars |
|---|---|---|
| The small model alone (two runs a task) | 0 | about 0.4 |
| The small model builds, small helpers check | 1 at best | about 0.5 to 0.8 |
| The small model builds, the middle model checks once, the small one repairs | 3 | about 1.0 |
| The middle model alone | 4 (a fifth was right, but over the time limit) | 0.79 |
| The large model alone | 6 | 2.61 |

**Read this with care.**

- The 6 tasks were **picked because** the small model had failed on them twice and the large one had been right once.
  So its 0 and the large model's 6 come from the picking. Only the rows between them tell you something.
- The last two rows are one run a task. That is very few.
- The prices are list prices.
- These runs were made before 0.4.0 was built. They compare models and ways of checking; they are not a measurement
  of this version.

Across the whole search, the small model was fully right both times on 5 of 24 real tasks.

On two small, clear tasks the small model was right too, for about a tenth and a third of the middle model's price
(0.010 against 0.097 dollars, and 0.104 against 0.352).

## What we take from it

More helpers did not make a small model's work right. The right builder did. And for hard tasks the middle model is
**not** as good as the large one: it is cheaper, and you should know that when you choose.
