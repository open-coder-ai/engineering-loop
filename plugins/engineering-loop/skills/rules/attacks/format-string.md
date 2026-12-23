# Outside text used as a format
format-string | CWE-134 | CWE-134, OpenSSF, read 2026-12-23
How they get in: their text with `%n` becomes a print or log format, which reads or writes memory.
Build so: constant format, outside text as an argument. C/C++: `-Wformat=2 -Werror=format-security`.
Attack test: `%x%x`, `%n`, `%s%s%s`, `%@` as a name: printed as typed. `100% done` passes.
Reviewer asks: is every format argument a constant or a string the program chose?
In plain words: a typed name could leak secrets or crash the app.
