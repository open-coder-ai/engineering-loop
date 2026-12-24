# A secret check that answers by its timing
timing-compare | CWE-208 | Python hmac documentation, read 2026-12-23
How they get in: a plain comparison stops at the first wrong character, so response times help them build the right value.
Build so: compare signatures, tokens and codes with the platform's constant-time function. Refuse a missing or empty value first.
Attack test: a signature wrong in the first byte, one wrong in the last, a short one and an empty one: all refused through the constant-time function. Comparing an order status with `==` passes.
Reviewer asks: is every comparison of a secret or signature with outside input made by a constant-time function?
In plain words: a patient stranger could forge a signed message or guess a key and act as someone else.
