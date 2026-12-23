# A forged or borrowed sign-in token
token-check | CWE-347 | RFC 8725, read 2026-12-23
How they get in: they edit a token, set its algorithm to `none` or another kind, or present one issued for a different service.
Build so: verify with a fixed list of algorithms and the key for that issuer, before reading claims. Require the expected issuer and audience, and an expiry in the future.
Attack test: `alg: none`; an HMAC signed with the public key; a changed `sub` with the old signature; another audience; an expired token: each 401. A fresh token from the right issuer passes.
Reviewer asks: is every token verified with a pinned algorithm, issuer, audience and expiry before use?
In plain words: someone could write their own pass and be treated as any user.
