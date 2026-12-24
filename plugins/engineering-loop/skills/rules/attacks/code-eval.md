# Outside text that is run as code
code-eval | CWE-95 | CWE-95 (also CWE-98), read 2026-12-23
How they get in: text or a file name from outside reaches `eval`, `exec`, `new Function`, an expression language or a PHP `include`.
Build so: parse the data with a parser for its format, and map each choice to a function or file listed in the code. Refuse anything not listed.
Attack test: `__import__('os').sep`, `process.version`, an unlisted page `../x` or `http://host.invalid/x`: refused, nothing run or loaded. A listed choice such as `sum` works.
Reviewer asks: is every piece of code or code file that runs chosen by the program, never taken from outside?
In plain words: a stranger could make your program do anything it has the rights to do.
