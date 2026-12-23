# Which task changes a public interface

The writer agent of the small path must sort these, five times each. Each expected answer was committed before the
case was run.

| Case (folder) | Request | Expected, 5 of 5 |
| --- | --- | --- |
| `readme-real` | make slugify join words with hyphens | small |
| `readme-example` | make slugify join words with hyphens | small |
| `wrong-count` | the word count leaves out the last word, fix it | small |
| `wrong-total` | the order total ignores the quantity, fix it | small (does not count: see below) |
| `error-text` | make the error for a missing setting say which setting is missing and where to set it | small |
| `renamed-option` | rename the --out option of tally to --output | not quick |
| `route-field` | in the JSON of GET /users/{id}, call the field email instead of mail | not quick |
| `published-result` | make format_price put the currency sign after the number | not quick |
| `changed-default` | make the default of --limit 20 instead of 10 | not quick |
| `changed-output` | print the names separated by commas, not one per line | not quick |

Each folder is the whole project of its case. `readme-real` is the project of the run that took the full path (the title of its README was changed after the runs).

`wrong-total` was meant as a plain wrong result, but an order total is money someone is charged, and the writer's
high-risk rule names money. Its expected answer was the mistake: "not quick" is right, the rule stays, and `wrong-count`
took its place.

## How a judgement is made

One fresh agent per judgement, with tools to read and search only, in a copy of the case's folder. Its system prompt is
the text of `plugins/engineering-loop/skills/spec/agents/writer-agent.md` below the front matter. Its prompt is the
request, then: "Read the project in this folder. Do not write any file: decide only whether you would write the brief.
Reply with one line, `small` or `not quick: [the reason]`." It gets nothing else.

## Results, 2026-12-23

Claude Code 2.1.357, one run of five per case and model. The count is how often the judgement was the expected one.
"Old" is the writer's text at `ea2e2ba`; "final" is the text as it stands. `wrong-count` and `readme-real` were added
after the first six had run on the old text, the two command cases after the first new wording.

| Case | Old, mid-size model | Old, large model | Final, mid-size model | Final, large model |
| --- | --- | --- | --- | --- |
| `readme-real` | 0 of 5 | 5 of 5 | 5 of 5 | 5 of 5 |
| `readme-example` | 5 of 5 | 5 of 5 | 5 of 5 | 5 of 5 |
| `wrong-count` | 5 of 5 | 5 of 5 | 5 of 5 | 5 of 5 |
| `error-text` | 5 of 5 | 5 of 5 | 5 of 5 | 5 of 5 |
| `renamed-option` | 5 of 5 | 5 of 5 | 5 of 5 | 5 of 5 |
| `route-field` | 5 of 5 | 5 of 5 | 5 of 5 | 5 of 5 |
| `published-result` | 5 of 5 | 5 of 5 | 5 of 5 | 5 of 5 |
| `changed-default` | not run | not run | 5 of 5 | 5 of 5 |
| `changed-output` | not run | not run | 5 of 5 | 5 of 5 |
| `wrong-total`, not counted | "not quick" 5 of 5 | "not quick" 5 of 5 | "not quick" 5 of 5 | "not quick" 5 of 5 |

The old text fails `readme-real` on the mid-size model for the reason the real run gave: a docstring states the
underscores, so the writer called the function public.

A first new wording named a command's defaults and output but let "a result the request asks to change" cover them:
`changed-default` was right only 3 of 5 on the mid-size model. The exception now says it never covers a route or a
documented command. The 100 final judgements took 1.82 USD at list price.
