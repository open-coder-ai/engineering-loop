# One person's page served to the next
private-cache | CWE-524 | MDN Cache-Control, read 2026-12-23
How they get in: a proxy, CDN or app cache keeps a signed-in reply and hands it to whoever asks for the same address.
Build so: send `Cache-Control: no-store`, or `private` where the browser may keep it, on personal replies. Put the user in the key of any server cache of personal data.
Attack test: user A loads `/account`, then user B and a signed-out client ask the same URL: neither sees A's data; the header holds `no-store` or `private`. A logo with `public, max-age=86400` passes.
Reviewer asks: is every reply or cache entry with one user's data closed to all other users?
In plain words: someone else could be shown your name, orders or messages.
