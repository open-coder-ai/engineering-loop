# An XML file that makes the reader fetch things
xml-entities | CWE-611 | OWASP XML External Entity Prevention, read 2026-12-23
How they get in: the document declares an entity pointing at a local file or an address, and the parser fetches it.
Build so: refuse documents with a DOCTYPE. If one is required, switch off external entities and DTD loading and limit expansion. Fail if the parser cannot set this.
Attack test: a DOCTYPE with an entity naming a local test file, one naming a local test address, and nested entities: refused; no file read, no request. `a &amp; b` passes.
Reviewer asks: is every parser of outside XML set, by code or documented default, to resolve no external entity?
In plain words: an uploaded file could make your server hand over its own files.
