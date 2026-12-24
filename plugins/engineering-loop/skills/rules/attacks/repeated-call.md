# The same action done again
repeated-call | CWE-837 | CWE-837 and Stripe idempotent requests, read 2026-12-23
How they get in: they replay a request, or a retry does it for them, and a refund, payment or coupon counts again.
Build so: record each action under a unique key the database enforces, before its effect. Send that key to the payment provider.
Attack test: the same refund twice, one coupon redeemed twice, a retry after a timeout: one effect only. Two different orders both pass.
Reviewer asks: does a second identical call find the first and add no effect?
In plain words: a customer could be charged twice, or someone refunded again and again.
