# A small archive that unpacks huge
archive-bomb | CWE-409 | CWE-409 and OWASP File Upload, read 2026-12-23
How they get in: they upload a tiny compressed file that expands until memory or disk is full.
Build so: unpack in chunks. Cap the bytes produced by the whole upload, and the file count if it holds several. Refuse beyond.
Attack test: one huge entry, 10,000 small ones, a false declared size: stopped, partial output removed. A normal archive passes.
Reviewer asks: is unpacked output capped for the whole upload (and, for multi-file formats, the file count too)?
In plain words: one uploaded file could take the service down.
