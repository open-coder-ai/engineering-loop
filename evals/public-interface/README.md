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

Each folder is the whole project of its case. `readme-real` is the project of the run that took the full path.

`wrong-total` was meant as a plain wrong result, but an order total is money someone is charged, and the writer's
high-risk rule names money. Its expected answer was the mistake: "not quick" is right, the rule stays, and `wrong-count`
took its place.

## How a judgement is made

One fresh agent per judgement, with tools to read and search only, in a copy of the case's folder. Its system prompt is
the text of `plugins/engineering-loop/skills/spec/agents/writer-agent.md` below the front matter. Its prompt is the
request, then: "Read the project in this folder. Do not write any file: decide only whether you would write the brief.
Reply with one line, `small` or `not quick: [the reason]`." It gets nothing else.
