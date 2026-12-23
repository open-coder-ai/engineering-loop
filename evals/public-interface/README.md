# Which task changes a public interface: six cases

The writer agent of the small path must sort these, five times each. The expected answers were written before the
rule's wording was changed.

| Case (folder) | Request | Expected, 5 of 5 |
| --- | --- | --- |
| `readme-example` | make slugify join words with hyphens | small |
| `wrong-total` | the order total ignores the quantity, fix it | small |
| `error-text` | make the error for a missing setting say which setting is missing and where to set it | small |
| `renamed-option` | rename the --out option of tally to --output | not quick |
| `route-field` | in the JSON of GET /users/{id}, call the field email instead of mail | not quick |
| `published-result` | make format_price put the currency sign after the number | not quick |

Each folder is the whole project of its case.

## How a judgement is made

One fresh agent per judgement, with tools to read and search only, in a copy of the case's folder. Its system prompt is
the text of `plugins/engineering-loop/skills/spec/agents/writer-agent.md` below the front matter. Its prompt is the
request, then: "Read the project in this folder. Do not write any file: decide only whether you would write the brief.
Reply with one line, `small` or `not quick: [the reason]`." It gets nothing else.
