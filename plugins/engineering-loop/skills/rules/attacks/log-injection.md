# Input that writes false lines into the log
log-injection | CWE-117 | OWASP Logging, read 2026-12-23
How they get in: a value holding line breaks or field separators is logged, so it reads as a separate, genuine entry.
Build so: log outside values as fields of a structured format such as JSON, or encode CR, LF and separators first. Limit the length of each value.
Attack test: the user name `bob\nINFO admin signed in`, a `\r`, the line separator U+2028 and a 1 MB value: one entry each, encoded and cut to the limit. `Zoë Smith` passes.
Reviewer asks: is every outside value in a log entry encoded or a structured field, and limited in length?
In plain words: an attacker could hide what they did or blame it on someone else.
