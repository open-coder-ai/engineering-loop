# A secret value that can be guessed
weak-random | CWE-338 | OWASP Cryptographic Storage Cheat Sheet, read 2026-12-23
How they get in: a reset link, session number or code made from an ordinary random generator or the clock can be predicted.
Build so: make every secret value with the platform's cryptographic random source. Make it too long to guess, or limit tries and lifetime for short codes.
Attack test: seed the ordinary generator the same way twice and ask for two tokens: they differ. A token built from time or user id: refused. `random.random()` for retry jitter or seeded test data passes.
Reviewer asks: does every value that grants access or must stay unguessable come from a cryptographic random source?
In plain words: a stranger could guess a user's reset link and take their account.
