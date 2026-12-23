# A quantity below zero or far too large
negative-amount | CWE-1284 | CWE-1284, read 2026-12-23
How they get in: they send a negative, zero or huge quantity, so a payment pays them or a total turns wrong.
Build so: before use, require the right number type within a lower and an upper bound. Refuse; do not clamp.
Attack test: quantity -1, 0, 1e12, "NaN", and a transfer of -50: each refused, nothing changed. Quantity 3 passes.
Reviewer asks: is every amount or quantity from outside bounded on both sides before use?
In plain words: someone could take money or goods by asking for less than nothing.
