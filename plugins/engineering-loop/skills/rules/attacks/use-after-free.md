# Memory used after it was freed
use-after-free | CWE-416 | CWE-416, Clang ASan, read 2026-12-23
How they get in: their input leads the program to a pointer whose memory was freed and reused, so new data passes as the old object.
Build so: give each object one owner (`unique_ptr`); in C, reset the pointer on free and every copy of it. Test under `-fsanitize=address`.
Attack test: use after close, close twice, fail halfway so cleanup runs, remove an item a callback holds: refused or no effect, ASan silent. Use then close passes.
Reviewer asks: after each free, is every copy of the pointer gone or reset before any later use?
In plain words: a visitor could crash the program or make it run their code.
