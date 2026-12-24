# A reply one request shaped, served to everyone
cache-poisoning | CWE-349 | RFC 9111 sections 4.1 and 7.1, read 2026-12-23
How they get in: they send a header or parameter that changes the reply but is not in the cache key, and the stored reply goes to everyone asking for that address.
Build so: let a stored reply depend only on what is in its key, headers named in `Vary` included. Add any other input to the key, stop using it, or send `Cache-Control: no-store`.
Attack test: ask once with `X-Forwarded-Host: evil.test` or a parameter left out of the key, then ask plainly: the second reply holds neither value. A page that differs by `Accept-Language`, sends `Vary: Accept-Language` and is cached passes.
Reviewer asks: is every request value that shapes a stored reply part of its cache key?
In plain words: one visitor could make your site show everyone else a broken or harmful page.
