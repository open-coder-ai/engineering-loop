# A line break that adds its own header
header-injection | CWE-113 | CWE-113, read 2026-12-23
How they get in: input holding a carriage return or line feed goes into an HTTP header, which ends early and starts whatever follows.
Build so: set headers through the framework's call and refuse outside values holding CR, LF or NUL. Where the form is known (file name, language), accept only that form.
Attack test: `a%0d%0aSet-Cookie: x=1` sent through the web layer, a bare `\n`, a `\r` in a redirect target or file name: refused, no added header. `annual report.pdf` passes.
Reviewer asks: can no outside value carrying a line break reach a header?
In plain words: a crafted link could plant a cookie or a false page in your users' browsers.
