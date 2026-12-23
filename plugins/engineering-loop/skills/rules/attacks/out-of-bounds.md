# Memory touched past its end
out-of-bounds | CWE-787 | CWE-787, Clang ASan, read 2026-12-23
How they get in: an outside length or index exceeds the buffer, so memory beside it is read or written.
Build so: check it against the real size first; refuse. C/C++: compile with `-O2 -D_FORTIFY_SOURCE=3 -fstack-protector-strong`; test under `-fsanitize=address`.
Attack test: index -1, index = size, length = size+1, a header overstating its size: refused, ASan silent. A buffer filled exactly passes.
Reviewer asks: is each access bounded by the buffer's size, or the buffer sized from the same length?
In plain words: a crafted file or message could crash the app or take it over.
