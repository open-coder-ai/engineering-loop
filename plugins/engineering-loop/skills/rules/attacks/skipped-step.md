# A step that is skipped
skipped-step | CWE-841 | OWASP WSTG-BUSL-06, read 2026-12-23
How they get in: they call a later step directly, or change the order afterwards, and get goods or approval unearned.
Build so: the server keeps the state and allows only listed moves. Re-check the earlier step's result when acting.
Attack test: ship an unpaid order, confirm before verifying, add items after payment, pay a cancelled order: each refused, state unchanged. The normal order passes.
Reviewer asks: does each step check the stored state left by the step before?
In plain words: someone could get what they never paid for or were never cleared for.
