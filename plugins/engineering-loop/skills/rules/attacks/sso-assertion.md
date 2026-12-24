# A signed sign-in answer used for something else
sso-assertion | CWE-347 | OWASP SAML Security Cheat Sheet, read 2026-12-23
How they get in: they add their own assertion beside a really signed one, bring one made for another service, or post an old one again.
Build so: take the user only from the element whose signature verified against the configured key, never one in the message. Require your audience, destination, recipient, time window and, if you began the sign-in, its request id. Accept each assertion once.
Attack test: a second unsigned assertion, another app's audience or `Destination`, an expired one, the same answer twice, their own key in `KeyInfo`: each refused, no session. A fresh signed answer for this service signs in once.
Reviewer asks: is the user taken only from signed, unexpired, unused content meant for this service?
In plain words: someone could sign in as any of your users.
