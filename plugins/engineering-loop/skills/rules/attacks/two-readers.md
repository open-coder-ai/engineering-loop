# The check reads one thing, the program another
two-readers | CWE-436 | CWE-436, CWE-444, RFC 8259 §4, RFC 9112 §6.3, read 2026-12-24
How they get in: they write input that your check reads one way and the code behind it another.
Build so: parse once, then check and use that same result. Pass on the checked value written out anew, not the raw text. Refuse input with two readings.
Attack test: `{"role":"user","role":"admin"}`, a request with both `Content-Length` and `Transfer-Encoding`, `http://app.example.com\@evil.test/`: refused, or acted on only as checked. One parsed object, checked and sent on, passes.
Reviewer asks: is what gets used or forwarded exactly the result that was checked?
In plain words: a request your guard approved could do something it never saw.
