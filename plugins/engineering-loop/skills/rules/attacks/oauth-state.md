# A sign-in answer the user never asked for
oauth-state | CWE-352 | RFC 9700, read 2026-12-23
How they get in: they send a victim a callback link carrying the attacker's own code, and the victim is linked to the attacker's account.
Build so: send a one-time `state` bound to this browser, or PKCE with a server that enforces it, and check it at the callback. Refuse before exchanging the code.
Attack test: callback with no `state`, a made-up one, one from another browser, and a used one: refused, no token request, no account linked. The callback of a flow this browser started passes.
Reviewer asks: does the callback prove this browser started the flow before it uses the code?
In plain words: you could end up saving your data into a stranger's account.
