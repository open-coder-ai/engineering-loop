# A size that wraps around
integer-overflow | CWE-190 | CWE-190, Clang UBSan, read 2026-12-23
How they get in: a huge count wraps a sum or product to a small number, so too little is allocated or a limit passes.
Build so: range-check first or use checked arithmetic (`__builtin_mul_overflow`, `checked_mul`, `multiplyExact`); refuse overflow. Test C/C++ with `-fsanitize=undefined,unsigned-integer-overflow`.
Attack test: count 0xFFFFFFFF, SIZE_MAX/item+1, INT_MAX plus 1, -1: refused, nothing allocated. 1000 passes.
Reviewer asks: is every sum or product that sizes memory or meets a limit checked, or bounded by constants?
In plain words: one absurd number could crash the program or open its memory to a stranger.
