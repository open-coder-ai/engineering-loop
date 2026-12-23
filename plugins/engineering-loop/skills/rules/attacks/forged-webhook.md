# A false message from a provider
forged-webhook | CWE-345 | Stripe webhooks, read 2026-12-23
How they get in: they post a made-up "payment succeeded" to the webhook address, or replay an old real one.
Build so: before acting, verify the signature over the raw body and its age. Skip event ids already handled.
Attack test: no signature, a wrong one, a changed body, an hour-old timestamp: refused, nothing done; the same event twice acts once. A freshly signed event passes.
Reviewer asks: is the signature verified before anything in the body is trusted?
In plain words: a stranger could mark their order as paid.
