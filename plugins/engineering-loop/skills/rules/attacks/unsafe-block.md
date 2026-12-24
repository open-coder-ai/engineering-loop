# An unsafe block that trusts its caller
unsafe-block | CWE-758 | Rust Reference, undefined behavior, read 2026-12-23
How they get in: safe code passes a value that breaks what an `unsafe` block assumes: index, length, alignment or valid bytes.
Build so: check each assumption in the safe function before the block, or mark the function `unsafe`. State the check in a `// SAFETY:` comment. Tie a returned reference's lifetime to every input it can point into.
Attack test: empty slice, index = len, a misaligned address, invalid UTF-8: error or panic before the block. A valid input passes.
Reviewer asks: is each condition the `unsafe` block relies on guaranteed for every safe caller?
In plain words: odd input could corrupt memory in a program thought to be safe.
