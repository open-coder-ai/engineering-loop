# Outside text that the template engine runs
template-injection | CWE-1336 | CWE-1336; Jinja Sandbox docs, read 2026-12-23
How they get in: text from outside becomes part of the template itself, so expressions in it run on the server or in the page.
Build so: keep templates fixed and pass outside text only as values. Where users must write templates, render in the engine's sandbox with only plain data and resource limits.
Attack test: a name `{{7*7}}`, `${7*7}` or `<%= 7*7 %>` shows as typed, never `49`; a user template reaching for an object's internals is refused. `Ben {the builder}` passes.
Reviewer asks: is all template source fixed in code, or else rendered in a sandbox?
In plain words: a visitor could take over the server or read its secrets.
