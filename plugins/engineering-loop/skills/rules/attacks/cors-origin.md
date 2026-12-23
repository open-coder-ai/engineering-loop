# Any website may read the user's data
cors-origin | CWE-942 | MDN CORS guide, read 2026-12-23
How they get in: the server echoes whatever `Origin` asks, or matches it loosely, and allows credentials, so a foreign page reads signed-in replies.
Build so: compare `Origin` exactly with a fixed list, return only a listed one, and add `Vary: Origin`. Keep `*` for public data sent without credentials.
Attack test: `Origin: https://evil.example`, `https://app.example.com.evil.example`, `https://evilexample.com`, `null`: no allow header returned. The listed app origin passes; `*` on a public file list passes.
Reviewer asks: is every origin allowed to read credentialed replies matched exactly against the server's own list?
In plain words: any site you visit could read your private data from this service.
