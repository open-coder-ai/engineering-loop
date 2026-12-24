# A table cell that the spreadsheet runs
csv-formula | CWE-1236 | OWASP CSV Injection; CWE-1236, read 2026-12-23
How they get in: a saved value starting like a formula is exported, and the spreadsheet of whoever opens the file runs it.
Build so: prefix outside text starting with = + - @, a tab or a line break with a tab or apostrophe. Write rows with a CSV library, so quotes and separators stay inside their cell. Keep real numbers numeric.
Attack test: `=1+2`, `+1`, `-1+1`, `@SUM(A1)`, a tab before `=1`, and `a",=1+2`: each opens as text in one cell. The numeric amount `-12.50` stays a number.
Reviewer asks: does every outside text cell that starts like a formula get a harmless prefix, and stay in its own cell?
In plain words: opening your export could send a user's data to a stranger.
