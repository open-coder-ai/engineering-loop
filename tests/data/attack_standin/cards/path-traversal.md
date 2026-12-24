# A file name that leaves its folder
path-traversal | CWE-22 | OWASP Path Traversal, read 2026-12-24
How they get in: a file name from outside holds `../` or a link, and the program opens what it points to.
Build so: join, resolve links, then check that the result lies under the allowed folder. Refuse.
Attack test: `../../secret`, an absolute path, a link that points out: refused. `v1..2.txt` passes.
Reviewer asks: is every open of an outside name preceded by a check of the resolved path?
In plain words: a visitor could read files on the server that were never meant for them.
